import calendar
import datetime
import re
import sys
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from app.cache_utils import invalidate_after_commit, invalidate_obj
from app.models import CustomUser, GameType
from discordbot.models import DiscordEvent, DiscordMessageLog
from discordbot.signup_delivery import clear_signup_success_gates
from draft.services.team import apply_draft_options
from events.admission import NOT_ACCEPTING_MESSAGE, ensure_self_serve
from events.capacity import (
    count_seats,
    has_free_seat,
    lock_event,
    seat_holding_statuses,
)
from events.constants import (
    EVENT_REOPEN_TRANSITIONS,
    EVENT_RESTART_TRANSITIONS,
    EVENT_STATE_TRANSITIONS,
    REGISTERED_SIGNUP_STATUSES,
    ActorRole,
    Commitment,
    EventState,
    RepeatFrequency,
    SignupAction,
    SignupMeans,
    SignupOpenMode,
    SignupStatus,
    SignupType,
)
from events.discord import (
    notify_create_discord_event,
    notify_mark_interested,
    notify_new_event,
    notify_signup_changed,
)
from events.discord.gates import repeater_generates
from events.eligibility import (
    EligibilityResult,
    ReasonCode,
    Severity,
    claim_friend_id,
    clear_eligibility,
    eligibility_values,
    evaluate_signup,
    refresh_unmet_requirements,
    stamp_eligibility,
    validate_friend_id,
)
from events.exceptions import SpotTransferRefused
from events.ledger import (
    SignupActor,
    latest_restorable_withdrawal,
    record_signup_change,
    require_staff_reason,
    snapshot,
)
from events.line import (
    forfeits_on_withdraw,
    restamp_to_back,
    restamps_on_switch,
    restore_place,
    same_gate_distance,
    start_first_fields,
    swap_places,
    waitlist_rank,
)
from events.models import (
    DiscordEventConfigMixin,
    DiscordTournamentConfigMixin,
    DotaLobbyConfigMixin,
    Event,
    EventConfigMixin,
    EventRepeater,
    EventSignup,
    EventTeam,
    ReadyCheck,
    SignupLedgerEntry,
    TournamentTemplateMixin,
)
from events.overrides import (
    OverrideRequired,
    Violation,
    check_overrides,
    org_override_settings,
)
from events.ready_check_constants import (
    DROPPED_SIGNUP_MESSAGE,
    REMOVED_SIGNUP_STATUSES,
    ReadyCheckEntryState,
    ReadyCheckPhase,
)
from events.ready_check_core import (
    cancel_ready_check,
    check_scope,
    enrol_signup_if_live,
    live_ready_check,
    ready_check_promotion_status,
    scope_statuses,
)
from events.reopen import ReopenNotPermitted, reopen_event
from events.roster import (
    RosterPhase,
    RosterSyncResult,
    joins_roster,
    leaving_statuses,
    roster_phase,
    roster_statuses,
    start_phase,
    team_bound_user_pks,
)
from events.schemas import DotaModalConfig, SignupSnapshot
from events.signup_schedule import SIGNUP_OPEN_POLICY_FIELDS, apply_signup_open_policy
from events.tasks import delete_discord_scheduled_event
from lobby.passwords import PasswordMode, generate_password
from org.membership import resolve_or_create_org_user
from org.mmr import game_for_event
from org.mmr_official import apply_official_org_mmr
from org.models import OrgUser
from org.models_profiles import PlayerDotaProfile
from org.permissions import has_org_admin_access
from org.standing import api as standing
from org.standing.cache import StandingCache
from telemetry.logging import get_logger
from tournament.models import Team, Tournament
from user.models import PositionsModel

if TYPE_CHECKING:
    from discordbot.models import DiscordEvent
    from events.schemas import SignupInputPatch

logger = get_logger(__name__)
log = get_logger(__name__)


RANK_STATUS_DISALLOWED_MESSAGES = {
    "active": "This event does not accept active MMR signups.",
    "previous": "This event does not accept previous-rank signups.",
    "never": "This event does not accept Battle Cup–only signups.",
}

SCREENSHOT_URL_RE = re.compile(r"^https?://.+\.(png|jpe?g|webp)(\?.*)?$", re.IGNORECASE)
SCREENSHOT_BAD_URL_MESSAGE = "Screenshot must be a direct .png/.jpg/.jpeg/.webp URL."


def clear_signup_dedup_state(event_id: int) -> dict[str, int]:
    return clear_signup_success_gates(event_id)


def _validate_screenshot_url(url: str | None) -> None:
    if url and not SCREENSHOT_URL_RE.match(url):
        raise ValidationError(SCREENSHOT_BAD_URL_MESSAGE, code="screenshot_bad_url")


def check_requirements(event: Event, user: CustomUser) -> bool:
    """Check if user meets event confirmation requirements."""
    return evaluate_signup(event, user, for_staff_placement=True).clean


def _decide_signup_status(event: Event, result: EligibilityResult) -> SignupStatus:
    """Status for a signup taking a seat. Auto-approve events approve (or
    confirm) eligible players and hold the rest for staff; manual-approval
    events leave everyone at RSVP."""
    if not event.auto_approve:
        return SignupStatus.RSVP
    if result.approval or result.blocking:
        return SignupStatus.PENDING_APPROVAL
    if event.auto_confirm:
        return SignupStatus.CONFIRMED
    return SignupStatus.APPROVED


def _roster_add_if_joins(signup: EventSignup) -> None:
    """Add the player when their status joins the roster in the current phase.
    Never removes: a status outside the roster leaves existing membership alone."""
    if joins_roster(signup.event, signup.status):
        add_user_to_tournament(signup.event, signup.user)


def _log_kept_on_team(
    event: Event, tournament: Tournament, user_id: int, **context: str
) -> None:
    log.info(
        "event_roster_sync_skipped_team_member",
        system="events",
        subsystem="services",
        event_id=event.pk,
        tournament_id=tournament.pk,
        user_id=user_id,
        **context,
    )


def _roster_remove_if_left(signup: EventSignup) -> None:
    """Remove the player when their status no longer joins the roster. This
    is an explicit staff or player action, so it also drops them from their
    team; only the bulk sync in sync_event_roster keeps team members."""
    if joins_roster(signup.event, signup.status):
        return
    remove_user_from_tournament(signup.event, signup.user)


def _create_action(
    existing: EventSignup | None, *, for_staff_placement: bool
) -> SignupAction:
    if for_staff_placement:
        return SignupAction.STAFF_ADDED
    if existing is None:
        return SignupAction.SIGNED_UP
    if existing.status == SignupStatus.TENTATIVE:
        return SignupAction.SWITCHED_COMMITMENT
    if existing.first_signed_up_at is not None:
        return SignupAction.RESIGNED_UP
    return SignupAction.SIGNED_UP


def _existing_signup_or_refuse(event: Event, user: CustomUser) -> EventSignup | None:
    """The user's returnable signup on the event, or None; raise if it can't return."""
    existing = (
        EventSignup.objects.nocache()
        .select_related("user__base_profile")
        .filter(event=event, user=user)
        .first()
    )
    if existing:
        logger.info(
            "signup_existing_found",
            system="events",
            subsystem="services",
            user_id=user.pk,
            event_id=event.pk,
            status=existing.status,
            signup_id=existing.id,
        )
        if existing.status == SignupStatus.DROPPED:
            raise ValueError(DROPPED_SIGNUP_MESSAGE)
        if existing.status not in _RETURNABLE_STATUSES:
            raise ValueError("User has already signed up for this event.")
    return existing


@transaction.atomic
def _create_signup(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
    for_staff_placement: bool = False,
    reason: str = "",
) -> EventSignup:
    """Internal: create a signup, or bring the user's CANCELLED, REJECTED or
    TENTATIVE row back in place, with no state check.

    Handles waitlist placement, auto-approve / auto-confirm, the line rules,
    tournament addition, and notify hooks. State authorization is the caller's job.

    INVARIANT: invalidate_after_commit MUST be registered before any transaction.on_commit
    notify hook. Notify handlers may re-query, and reading through a stale cache would
    re-warm it with stale data.
    """
    existing = _existing_signup_or_refuse(event, user)
    action = _create_action(existing, for_staff_placement=for_staff_placement)
    signup_type = SignupType.TEAM if event_team else SignupType.USER
    result = evaluate_signup(event, user, for_staff_placement=for_staff_placement)
    eligibility = eligibility_values(result)

    locked = lock_event(event)
    waitlisted = not has_free_seat(locked)
    status = (
        SignupStatus.WAITLISTED if waitlisted else _decide_signup_status(event, result)
    )
    waitlist_position = _next_waitlist_position(locked) if waitlisted else None
    before: SignupSnapshot | None = None
    if existing is None:
        signup = EventSignup.objects.create(
            event=event,
            user=user,
            event_team=event_team,
            signup_type=signup_type,
            status=status,
            waitlist_position=waitlist_position,
            self_made=not for_staff_placement,
            **eligibility,
        )
    else:
        before = _ranked_snapshot(existing)
        prior_status = existing.status
        restamp = _return_restamp_reason(
            existing, locked, for_staff_placement=for_staff_placement
        )
        existing.event = locked
        existing.status = status
        existing.commitment = Commitment.MAIN
        existing.event_team = event_team
        existing.signup_type = signup_type
        existing.self_made = not for_staff_placement
        existing.waitlist_position = waitlist_position
        for name, value in eligibility.items():
            setattr(existing, name, value)
        fields = [
            "status",
            "commitment",
            "event_team",
            "signup_type",
            "self_made",
            "waitlist_position",
            *eligibility,
            "updated_at",
        ]
        if restamp is not None:
            fields += restamp_to_back(existing, reason=restamp)
            if existing.first_signed_up_at is None:
                fields += start_first_fields(existing)
        existing.save(update_fields=fields)
        signup = existing
        context: dict[str, Any] = {
            "system": "events",
            "subsystem": "services",
            "signup_id": signup.pk,
            "user_id": user.pk,
            "event_id": event.pk,
            "prior_status": prior_status,
            "status": status,
            "restamp_reason": restamp,
        }
        if prior_status == SignupStatus.TENTATIVE:
            logger.info("signup_switched_to_main_in_place", **context)
        else:
            logger.info("signup_resigned_up_in_place", **context)

    if not waitlisted:
        _roster_add_if_joins(signup)
    _record_leaf(
        signup,
        event=locked,
        actor=actor,
        action=action,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
    )
    invalidate_after_commit(event)
    log.info(
        "signup_post_commit_hooks_scheduled",
        system="events",
        subsystem="services",
        signup_id=signup.pk,
        event_id=event.pk,
    )
    transaction.on_commit(lambda: notify_signup_changed(event))
    if status in (SignupStatus.CONFIRMED, SignupStatus.APPROVED):
        transaction.on_commit(lambda: notify_mark_interested(event, user.pk))
    return signup


_RETURNABLE_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.CANCELLED, SignupStatus.REJECTED, SignupStatus.TENTATIVE}
)


def _return_restamp_reason(
    signup: EventSignup, event: Event, *, for_staff_placement: bool
) -> str | None:
    """Why a returning row goes to the back of the line, or None to keep its place."""
    if for_staff_placement:
        return "staff_add"
    if signup.first_signed_up_at is None:
        return "bare_decline"
    if signup.status == SignupStatus.TENTATIVE:
        return "switch" if restamps_on_switch(event) else None
    return "resign_up" if forfeits_on_withdraw(event) else None


def _next_waitlist_position(event: Event) -> int:
    max_pos = (
        EventSignup.objects.nocache()
        .filter(event=event, status=SignupStatus.WAITLISTED)
        .aggregate(max_pos=models.Max("waitlist_position"))["max_pos"]
    )
    return (max_pos or 0) + 1


@transaction.atomic
def process_rsvp(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
) -> EventSignup:
    """Public-path signup. Self-serve admission applies (events.admission)."""
    log.info(
        "process_rsvp_started",
        system="events",
        subsystem="services",
        event_id=event.pk,
        user_id=user.pk,
    )
    event = _reread_event(event)
    ensure_self_serve(event, user, intent=Commitment.MAIN)
    signup = _create_signup(event, user, event_team=event_team, actor=actor)
    # Defer signup_created log until the outermost atomic commits — otherwise
    # rollback paths produce a log claiming a signup that doesn't persist.
    transaction.on_commit(
        lambda: log.info(
            "signup_created",
            system="events",
            subsystem="services",
            signup_id=signup.pk,
            status=signup.status,
            event_id=event.pk,
            user_id=user.pk,
        )
    )
    return signup


@transaction.atomic
def create_tentative_signup(
    event: Event, user: CustomUser, *, actor: SignupActor
) -> EventSignup:
    """Mark the user Maybe (TENTATIVE), in place on any existing row.

    Funnel point for both the DRF action and the Discord tentative button.

    Behavior:
      - Self-serve admission applies (events.admission).
      - If existing TENTATIVE signup -> raise ValueError (already tentative).
      - If existing DROPPED signup -> raise ValueError; the row is kept.
      - If existing seat-holding or WAITLISTED row -> switch it to Maybe in
        place; a freed seat promotes from the waitlist.
      - If existing CANCELLED/REJECTED row -> bring it back as Maybe in place.
      - Records one ledger entry and dispatches notify_signup_changed once.
    """
    event = _reread_event(event)
    ensure_self_serve(event, user, intent=Commitment.MAYBE)

    locked = lock_event(event)
    existing = (
        EventSignup.objects.nocache()
        .select_related("user__base_profile")
        .filter(event=event, user=user)
        .first()
    )
    action = _create_action(existing, for_staff_placement=False)
    before: SignupSnapshot | None = None
    prior_status: str | None = None
    if existing is None:
        signup = EventSignup.objects.create(
            event=event,
            user=user,
            status=SignupStatus.TENTATIVE,
            self_made=True,
        )
    else:
        if existing.status == SignupStatus.TENTATIVE:
            raise ValueError("Already marked as tentative")
        if existing.status == SignupStatus.DROPPED:
            raise ValueError(DROPPED_SIGNUP_MESSAGE)
        before = _ranked_snapshot(existing)
        prior_status = existing.status
        withdrawing = prior_status not in REMOVED_SIGNUP_STATUSES
        if withdrawing:
            action = SignupAction.SWITCHED_COMMITMENT
        restamp = _maybe_restamp_reason(existing, locked)
        existing.event = locked
        existing.status = SignupStatus.TENTATIVE
        existing.commitment = Commitment.MAYBE
        existing.self_made = True
        existing.waitlist_position = None
        existing.event_team = None
        existing.signup_type = SignupType.USER
        fields = [
            "status",
            "commitment",
            "self_made",
            "waitlist_position",
            "event_team",
            "signup_type",
            *clear_eligibility(existing),
            "updated_at",
        ]
        if restamp is not None:
            fields += restamp_to_back(existing, reason=restamp)
            if existing.first_signed_up_at is None:
                fields += start_first_fields(existing)
        existing.save(update_fields=fields)
        signup = existing
        if withdrawing:
            standing.on_signup_withdrawn(
                signup, prior_status=prior_status, by_member=_by_member(actor)
            )
            _roster_remove_if_left(signup)
        context: dict[str, Any] = {
            "system": "events",
            "subsystem": "services",
            "signup_id": signup.pk,
            "user_id": user.pk,
            "event_id": event.pk,
            "prior_status": prior_status,
            "status": signup.status,
            "restamp_reason": restamp,
        }
        if withdrawing:
            logger.info("signup_switched_to_maybe_in_place", **context)
        else:
            logger.info("signup_resigned_up_in_place", **context)

    entry = _record_leaf(
        signup,
        event=locked,
        actor=actor,
        action=action,
        before=before,
        after=snapshot(signup, waitlist_rank=None),
    )
    if prior_status in seat_holding_statuses(locked):
        _promote_from_waitlist(locked, cause=entry)
    # invalidate_after_commit is on_commit-aware internally; do NOT wrap.
    invalidate_after_commit(signup, event)
    # notify_signup_changed is NOT on_commit-aware; wrap explicitly.
    transaction.on_commit(lambda: notify_signup_changed(event))
    return signup


def _maybe_restamp_reason(signup: EventSignup, event: Event) -> str | None:
    """Why a row turning Maybe goes to the back of the line, or None to keep its place."""
    if signup.first_signed_up_at is None:
        return "bare_decline"
    if signup.status in REMOVED_SIGNUP_STATUSES:
        return "resign_up" if forfeits_on_withdraw(event) else None
    return "switch" if restamps_on_switch(event) else None


@transaction.atomic
def decline_signup(
    event: Event, user: CustomUser, *, actor: SignupActor
) -> EventSignup:
    """Record that a user declined an event.

    Withdraws an existing active/tentative signup, or creates a CANCELLED row so
    a user who never signed up still appears in the Declined list.
    Raises ValueError if the user has already declined.
    """
    event = _reread_event(event)
    existing = (
        EventSignup.objects.nocache()
        .select_related("user__base_profile")
        .filter(event=event, user=user)
        .first()
    )
    if existing is None:
        signup = EventSignup.objects.create(
            event=event, user=user, status=SignupStatus.CANCELLED
        )
        _record_leaf(
            signup, event=event, actor=actor, action=SignupAction.DECLINED, before=None
        )
        invalidate_after_commit(signup, event)
        transaction.on_commit(lambda: notify_signup_changed(event))
        return signup

    if existing.status in REMOVED_SIGNUP_STATUSES:
        raise ValueError("Already declined")
    before = _ranked_snapshot(existing)
    prior_status = _withdraw(existing, by_member=_by_member(actor))
    entry = _record_leaf(
        existing,
        event=event,
        actor=actor,
        action=SignupAction.DECLINED,
        before=before,
    )
    if prior_status in seat_holding_statuses(event):
        _promote_from_waitlist(event, cause=entry)
    invalidate_after_commit(existing, event)
    transaction.on_commit(lambda: notify_signup_changed(event))
    return existing


def apply_signup_input(
    *, org_user: "OrgUser", event: Event, patch: "SignupInputPatch"
) -> "PlayerDotaProfile | None":
    """Idempotently write any provided fields onto the OrgUser's PlayerDotaProfile.

    Used by both the web `/signup/` endpoint and the Discord adapters so the
    write path is identical. Per-field branches:
      - steam_account_id: validate_friend_id (digits, range, site-wide
        uniqueness, never replaces a set ID), then fills an empty
        CustomUser.steam_account_id.
      - positions: priorities dict or list[int] of roles; writes pos_1..pos_5
        booleans and CustomUser.positions priorities.
      - rank_status: validated against event.allow_* flags on Dota events.
      - rank_medal, battle_cup_tier: written as-is.
      - rank_screenshot, battlecup_screenshot: URL shape validated, then written.

    Contract:
      - Fields not in `patch` are not touched (partial-patch semantics).
      - Multiple calls with the same `patch` are safe (idempotent).
      - Returns the PlayerDotaProfile when `patch` had any set fields, or
        None if `patch` was empty.
      - Cacheops invalidation is registered via invalidate_after_commit,
        which schedules via transaction.on_commit when a transaction is
        active and fires immediately otherwise. Do NOT wrap in an outer
        transaction.on_commit.
    """
    set_fields = patch.model_dump(exclude_unset=True)
    if not set_fields:
        return None

    user = org_user.user
    if "steam_account_id" in set_fields:
        validate_friend_id(set_fields["steam_account_id"], user)
    profile, _ = PlayerDotaProfile.objects.get_or_create(org_user=org_user)
    if "positions" in set_fields:
        # Two accepted input shapes (normalized to per-role priorities here):
        #   - dict {carry, mid, offlane, soft_support, hard_support} each 0..5
        #     (web modal — preserves real user-picked priorities)
        #   - list[int] in {1..5} (Discord adapter): slot order encodes
        #     priority. The Discord UI presents three sequential Selects
        #     ("1st choice / 2nd choice / 3rd choice") that emit role numbers
        #     in the order picked, e.g. [1, 3, 5] means "carry is 1st pick,
        #     offlane is 2nd, hard support is 3rd". We map list index + 1 →
        #     priority (Favorite → Can play → If team needs → I would rather
        #     not → Least Favorite), capping at 5. Duplicate role numbers
        #     keep their earliest slot.
        # Mapping role → pos_N: carry=1, mid=2, offlane=3, soft_support=4,
        # hard_support=5. PlayerDotaProfile.pos_N stays binary; the priorities
        # land on CustomUser.positions (PositionsModel).
        raw = set_fields["positions"]
        if isinstance(raw, dict):
            priorities = {
                "carry": int(raw.get("carry", 0) or 0),
                "mid": int(raw.get("mid", 0) or 0),
                "offlane": int(raw.get("offlane", 0) or 0),
                "soft_support": int(raw.get("soft_support", 0) or 0),
                "hard_support": int(raw.get("hard_support", 0) or 0),
            }
        else:
            _ROLE_BY_NUM = {
                1: "carry",
                2: "mid",
                3: "offlane",
                4: "soft_support",
                5: "hard_support",
            }
            priorities = {
                "carry": 0,
                "mid": 0,
                "offlane": 0,
                "soft_support": 0,
                "hard_support": 0,
            }
            for slot_idx, role_num in enumerate(raw or []):
                role = _ROLE_BY_NUM.get(role_num)
                if role and priorities[role] == 0:
                    priorities[role] = min(slot_idx + 1, 5)

        profile.pos_1 = priorities["carry"] > 0
        profile.pos_2 = priorities["mid"] > 0
        profile.pos_3 = priorities["offlane"] > 0
        profile.pos_4 = priorities["soft_support"] > 0
        profile.pos_5 = priorities["hard_support"] > 0

        # Write priorities to the user's main PositionsModel so the
        # edit-profile page reflects them. Auto-create the row if missing
        # (matches CustomUser.save() default).
        user_positions = user.positions
        if user_positions is None:
            user_positions = PositionsModel.objects.create()
            user.positions = user_positions
        changed = False
        for role, rating in priorities.items():
            if getattr(user_positions, role) != rating:
                setattr(user_positions, role, rating)
                changed = True
        if changed:
            user_positions.save(
                update_fields=[
                    "carry",
                    "mid",
                    "offlane",
                    "soft_support",
                    "hard_support",
                ]
            )
            invalidate_after_commit(user_positions, user)
    if "rank_status" in set_fields:
        status = set_fields["rank_status"]
        if event.game_type == GameType.DOTA2 and not DotaModalConfig.from_event(
            event
        ).allows_rank_status(status):
            raise ValidationError(
                RANK_STATUS_DISALLOWED_MESSAGES[status],
                code="rank_status_disallowed",
            )
        profile.declare_rank(status)

    if "rank_medal" in set_fields:
        profile.rank_medal = set_fields["rank_medal"] or ""

    if "battle_cup_tier" in set_fields:
        profile.battle_cup_tier = set_fields["battle_cup_tier"]

    if "rank_screenshot" in set_fields:
        _validate_screenshot_url(set_fields["rank_screenshot"])
        profile.rank_screenshot = set_fields["rank_screenshot"] or ""

    if "battlecup_screenshot" in set_fields:
        _validate_screenshot_url(set_fields["battlecup_screenshot"])
        profile.battlecup_screenshot = set_fields["battlecup_screenshot"] or ""

    if "steam_account_id" in set_fields:
        claim_friend_id(user, set_fields["steam_account_id"], event=event)
    profile.save()
    invalidate_after_commit(profile, org_user, event)
    refresh_unmet_requirements(org_user)
    log.info(
        "signup_input_applied",
        system="events",
        subsystem="services",
        set_fields=list(set_fields.keys()),
        profile_id=profile.pk,
        org_user_id=org_user.pk,
    )
    return profile


@transaction.atomic
def staff_add_signup(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
    reason: str = "",
) -> EventSignup:
    """Staff-path signup. Allowed during SIGNUPS_OPEN or ROLL_CALL."""
    if event.state not in (EventState.SIGNUPS_OPEN, EventState.ROLL_CALL):
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    _existing_signup_or_refuse(event, user)
    reason = require_staff_reason(
        event_id=event.pk,
        policy=event.staff_reason_policy,
        actor=actor,
        subject_id=user.pk,
        action=SignupAction.STAFF_ADDED,
        from_status=None,
        reason=reason,
    )
    # Admin-added users join the organization so per-org data (MMR, history)
    # has somewhere to live before they're approved.
    if event.organization_id:
        resolve_or_create_org_user(user, event.organization)
    signup = _create_signup(
        event,
        user,
        event_team=event_team,
        actor=actor,
        for_staff_placement=True,
        reason=reason,
    )
    if event.state == EventState.ROLL_CALL:
        lock_event(event)
        enrol_signup_if_live(signup, actor=actor)
    return signup


APPROVABLE_STATUSES = [
    SignupStatus.RSVP,
    SignupStatus.PENDING_APPROVAL,
    SignupStatus.WAITLISTED,
]


def _reread_event(event: Event) -> Event:
    # The caller's instance can come from cacheops and be stale.
    return Event.objects.nocache().get(pk=event.pk)


def _reread_signup(signup: EventSignup) -> None:
    signup.refresh_from_db(
        from_queryset=EventSignup.objects.nocache().select_related(
            "event", "user__base_profile"
        )
    )


def _require_reason(
    signup: EventSignup,
    *,
    actor: SignupActor,
    action: SignupAction,
    reason: str,
) -> str:
    return require_staff_reason(
        event_id=signup.event_id,
        policy=signup.event.staff_reason_policy,
        actor=actor,
        subject_id=signup.user_id,
        action=action,
        from_status=signup.status,
        reason=reason,
    )


def _record_leaf(
    signup: EventSignup,
    *,
    event: Event,
    actor: SignupActor,
    action: SignupAction,
    before: SignupSnapshot | None,
    after: SignupSnapshot | None = None,
    extra: dict[str, Any] | None = None,
    reason: str = "",
    rules_overridden: Sequence[str] = (),
    correlation_id: str = "",
    caused_by: SignupLedgerEntry | None = None,
) -> SignupLedgerEntry:
    return record_signup_change(
        event=event,
        subject=signup.user,
        actor=actor,
        action=action,
        signup=signup,
        before=before,
        after=after or snapshot(signup, extra=extra),
        reason=reason,
        rules_overridden=rules_overridden,
        caused_by=caused_by,
        correlation_id=correlation_id,
    )


@transaction.atomic
def approve_signup(
    signup: EventSignup,
    mmr_override: int | None = None,
    *,
    actor: SignupActor,
    reason: str = "",
) -> EventSignup:
    """Approve a signup, optionally setting the user's MMR."""
    lock_event(signup.event)
    _reread_signup(signup)
    if signup.status not in APPROVABLE_STATUSES:
        raise ValueError(f"Cannot approve signup in '{signup.status}' status.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.APPROVED, reason=reason
    )
    in_roll_call = signup.event.state == EventState.ROLL_CALL
    before = _ranked_snapshot(signup)
    extra: dict[str, Any] | None = None

    if mmr_override is not None:
        if signup.event.organization_id is None:
            raise ValueError("Cannot set MMR for an event without an organization.")
        org_user = resolve_or_create_org_user(signup.user, signup.event.organization)
        game_type = game_for_event(signup.event)
        apply_official_org_mmr(
            org_user,
            game_type,
            mmr_override,
            actor=actor.user,
            source="event_approve",
            extra_log={"event_id": signup.event.pk},
            log_unchanged=True,
        )
        extra = {"mmr_override": mmr_override, "game_type": int(game_type)}

    signup.status = SignupStatus.APPROVED
    signup.waitlist_position = None
    cleared = clear_eligibility(signup)
    signup.save(update_fields=["status", "waitlist_position", *cleared, "updated_at"])
    _roster_add_if_joins(signup)
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.APPROVED,
        before=before,
        extra=extra,
        reason=reason,
    )
    if in_roll_call:
        enrol_signup_if_live(signup, actor=actor)
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: notify_signup_changed(signup.event))
    return signup


@transaction.atomic
def reject_signup(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    _reread_signup(signup)
    if signup.status in REMOVED_SIGNUP_STATUSES:
        raise ValueError(f"Cannot reject signup in '{signup.status}' status.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.REJECTED, reason=reason
    )
    before = _ranked_snapshot(signup)
    prior_status = signup.status
    signup.status = SignupStatus.REJECTED
    signup.waitlist_position = None
    signup.save(update_fields=["status", "waitlist_position", "updated_at"])
    _roster_remove_if_left(signup)
    entry = _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.REJECTED,
        before=before,
        reason=reason,
    )
    if prior_status in seat_holding_statuses(signup.event):
        _promote_from_waitlist(signup.event, cause=entry)
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: notify_signup_changed(signup.event))
    return signup


@transaction.atomic
def confirm_signup(
    signup: EventSignup,
    *,
    actor: SignupActor,
    reason: str = "",
    fallback_reason: str = "",
    rules_overridden: Sequence[str] = (),
    correlation_id: str = "",
) -> EventSignup:
    """Confirm a signup (e.g., during roll call)."""
    _reread_signup(signup)
    if signup.status != SignupStatus.APPROVED:
        raise ValueError("Only approved signups can be confirmed.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.CONFIRMED, reason=reason
    )
    before = snapshot(signup)
    signup.status = SignupStatus.CONFIRMED
    signup.save(update_fields=["status", "updated_at"])
    _roster_add_if_joins(signup)
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.CONFIRMED,
        before=before,
        reason=reason or fallback_reason,
        rules_overridden=rules_overridden,
        correlation_id=correlation_id,
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: notify_signup_changed(signup.event))
    return signup


def _check_withdrawable(signup: EventSignup) -> None:
    if signup.status in REMOVED_SIGNUP_STATUSES:
        raise ValueError(f"Cannot cancel signup in '{signup.status}' status.")


def _withdraw(signup: EventSignup, *, by_member: bool) -> str:
    _check_withdrawable(signup)
    prior_status = signup.status
    signup.status = SignupStatus.CANCELLED
    signup.waitlist_position = None
    signup.save(update_fields=["status", "waitlist_position", "updated_at"])
    standing.on_signup_withdrawn(signup, prior_status=prior_status, by_member=by_member)
    _roster_remove_if_left(signup)
    # Log on commit, not on entry — same reason as signup_created in process_rsvp:
    # callers may roll back the outer transaction, in which case the cancellation
    # never persisted.
    transaction.on_commit(
        lambda: log.info(
            "signup_cancelled",
            system="events",
            subsystem="services",
            signup_id=signup.pk,
            prior_status=prior_status,
            event_id=signup.event_id,
            user_id=signup.user_id,
        )
    )
    return prior_status


@transaction.atomic
def cancel_signup(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    _reread_signup(signup)
    _check_withdrawable(signup)
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.WITHDREW, reason=reason
    )
    before = _ranked_snapshot(signup)
    prior_status = _withdraw(signup, by_member=_by_member(actor))
    entry = _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.WITHDREW,
        before=before,
        reason=reason,
    )
    if prior_status in seat_holding_statuses(signup.event):
        _promote_from_waitlist(signup.event, cause=entry)
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: notify_signup_changed(signup.event))
    return signup


def _ranked_snapshot(signup: EventSignup) -> SignupSnapshot:
    return snapshot(signup, waitlist_rank=waitlist_rank(signup))


def _by_member(actor: SignupActor) -> bool:
    return actor.role == ActorRole.MEMBER


def _staff_or_system_actor(user: CustomUser | None) -> SignupActor:
    if user is None:
        return SignupActor.system()
    return SignupActor(user=user, role=ActorRole.STAFF, means=SignupMeans.WEB)


def _promote_one(
    locked: Event, signup: EventSignup, *, cache: StandingCache
) -> EventSignup:
    signup.event = locked
    signup.waitlist_position = None
    result = evaluate_signup(
        locked, signup.user, for_staff_placement=True, standing_cache=cache
    )
    stamped = stamp_eligibility(signup, result)
    signup.status = ready_check_promotion_status(
        locked, _decide_signup_status(locked, result), signup
    )
    _roster_add_if_joins(signup)
    signup.save(update_fields=["status", "waitlist_position", *stamped, "updated_at"])
    invalidate_after_commit(signup)
    return signup


def _promote_from_waitlist(
    event: Event,
    *,
    cause: SignupLedgerEntry | None,
    actor: SignupActor | None = None,
) -> list[EventSignup]:
    """Promote waitlisted signups into every free seat, in line order as
    reordered by the org's standing tracks.

    Promotions are recorded as system rows unless ``actor`` names who caused
    them (a ready check operator)."""
    locked = lock_event(event)
    promoted: list[EventSignup] = []
    if has_free_seat(locked):
        candidates = list(
            EventSignup.objects.nocache()
            .filter(event=locked, status=SignupStatus.WAITLISTED)
            .select_related("user__base_profile")
            .in_line_order()
        )
        cache = StandingCache()
        correlation_id = cause.correlation_id if cause is not None else ""
        promoter = actor or SignupActor.system(correlation_id=correlation_id)
        in_roll_call = locked.state == EventState.ROLL_CALL
        for candidate in standing.promotion_order(locked, candidates, cache=cache):
            if not has_free_seat(locked):
                break
            before = snapshot(
                candidate, waitlist_rank=_rank_among(candidate, candidates, promoted)
            )
            promoted.append(_promote_one(locked, candidate, cache=cache))
            record_signup_change(
                event=locked,
                subject=candidate.user,
                actor=promoter,
                action=SignupAction.PROMOTED,
                signup=candidate,
                before=before,
                after=snapshot(candidate, waitlist_rank=None),
                caused_by=cause,
                correlation_id=correlation_id,
            )
            if in_roll_call:
                enrol_signup_if_live(candidate, actor=promoter)
    if promoted:
        invalidate_after_commit(locked)
    return promoted


def _rank_among(
    signup: EventSignup, line: list[EventSignup], gone: list[EventSignup]
) -> int:
    gone_pks = {g.pk for g in gone}
    ahead = line[: line.index(signup)]
    return 1 + sum(1 for s in ahead if s.pk not in gone_pks)


@transaction.atomic
def unconfirm_signup(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    """Revert a confirmed signup back to approved (e.g., during roll call adjustments)."""
    _reread_signup(signup)
    if signup.status != SignupStatus.CONFIRMED:
        raise ValueError("Only confirmed signups can be unconfirmed.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.UNCONFIRMED, reason=reason
    )
    check = None
    if signup.event.state == EventState.ROLL_CALL:
        check = live_ready_check(lock_event(signup.event), lock=True)
    before = snapshot(signup)
    signup.status = SignupStatus.APPROVED
    signup.save(update_fields=["status", "updated_at"])
    _roster_remove_if_left(signup)
    if check is not None:
        check.entries.filter(
            signup_id=signup.pk, state=ReadyCheckEntryState.CONFIRMED
        ).update(
            state=ReadyCheckEntryState.PENDING, confirmed_via="", confirmed_at=None
        )
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.UNCONFIRMED,
        before=before,
        reason=reason,
        correlation_id=f"rc{check.pk}:unconfirm" if check is not None else "",
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: notify_signup_changed(signup.event))
    return signup


@transaction.atomic
def demote_to_waitlist(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    """Move an active signup to the end of the waitlist. Staff fill the freed
    seat by hand; nobody is promoted."""
    _reread_signup(signup)
    if signup.status in (*REMOVED_SIGNUP_STATUSES, SignupStatus.WAITLISTED):
        raise ValueError(f"Cannot demote signup in '{signup.status}' status.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.DEMOTED, reason=reason
    )
    lock_event(signup.event)
    before = snapshot(signup, waitlist_rank=None)
    signup.status = SignupStatus.WAITLISTED
    signup.waitlist_position = _next_waitlist_position(signup.event)
    restamped = restamp_to_back(signup, reason="demote")
    signup.save(update_fields=["status", "waitlist_position", *restamped, "updated_at"])
    _roster_remove_if_left(signup)
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.DEMOTED,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: notify_signup_changed(signup.event))
    return signup


@transaction.atomic
def reinstate_signup(
    signup: EventSignup,
    *,
    actor: SignupActor,
    for_staff_placement: bool = True,
    reason: str = "",
) -> EventSignup:
    """Bring a removed signup back into the active list.

    Behavior depends on event state:
      - signups_open: CANCELLED → the status a new signup would get
                      (``_decide_signup_status``), or WAITLISTED if full.
      - roll_call:    CANCELLED or REJECTED → APPROVED, so the player
                      reappears in the Awaiting Confirmation list and admins
                      can re-confirm without leaving the rollcall screen.
    DROPPED is reinstated like CANCELLED, by staff only; a DROPPED entry in
    the live ready check becomes EXCUSED.
    Staff reinstate with withdrawal history delegates to ``void_withdrawal``
    when the restore fits under capacity. Otherwise, while signups are open
    it falls back to the plain reinstate (waitlisted when full); in roll call
    it refuses, because only an explicit void may seat over capacity.
    """
    _reread_signup(signup)
    event = signup.event
    if signup.status == SignupStatus.DROPPED and not for_staff_placement:
        raise ValueError(DROPPED_SIGNUP_MESSAGE)
    if event.state == "roll_call":
        if signup.status not in (
            SignupStatus.CANCELLED,
            SignupStatus.REJECTED,
            SignupStatus.DROPPED,
        ):
            raise ValueError(
                "Only removed or rejected signups can be reinstated during roll call."
            )
        delegate = _void_delegation(signup, for_staff_placement=for_staff_placement)
        if delegate == _VoidDelegation.OVER_CAPACITY:
            raise ValueError(RESTORE_OVER_CAPACITY_MESSAGE)
        if delegate == _VoidDelegation.VOID:
            return void_withdrawal(signup, actor=actor, reason=reason)
        reason = _require_reason(
            signup, actor=actor, action=SignupAction.REINSTATED, reason=reason
        )
        before = _ranked_snapshot(signup)
        locked = lock_event(event)
        check = live_ready_check(locked, lock=True)
        was_dropped = signup.status == SignupStatus.DROPPED
        restamp = _reinstate_restamp_reason(
            signup,
            locked,
            for_staff_placement=for_staff_placement,
            waitlisted=False,
        )
        signup.status = SignupStatus.APPROVED
        signup.waitlist_position = None
        signup.commitment = Commitment.MAIN
        cleared = clear_eligibility(signup)
        signup.save(
            update_fields=[
                "status",
                "waitlist_position",
                "commitment",
                *cleared,
                *_reinstate_restamp(signup, restamp),
                "updated_at",
            ]
        )
        if check is not None and was_dropped:
            check.entries.filter(
                signup_id=signup.pk, state=ReadyCheckEntryState.DROPPED
            ).update(state=ReadyCheckEntryState.EXCUSED)
        _record_reinstated(
            signup, before, event=event, actor=actor, check=check, reason=reason
        )
        enrol_signup_if_live(signup, actor=actor)
        invalidate_after_commit(signup, event)
        transaction.on_commit(lambda: notify_signup_changed(event))
        return signup

    if signup.status not in (SignupStatus.CANCELLED, SignupStatus.DROPPED):
        raise ValueError("Only cancelled signups can be reinstated.")
    if event.state != "signups_open":
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    if (
        _void_delegation(signup, for_staff_placement=for_staff_placement)
        == _VoidDelegation.VOID
    ):
        return void_withdrawal(signup, actor=actor, reason=reason)
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.REINSTATED, reason=reason
    )
    before = _ranked_snapshot(signup)
    locked = lock_event(event)
    result = evaluate_signup(
        locked, signup.user, for_staff_placement=for_staff_placement
    )
    waitlisted = not has_free_seat(locked)
    restamp = _reinstate_restamp_reason(
        signup, locked, for_staff_placement=for_staff_placement, waitlisted=waitlisted
    )
    if waitlisted:
        signup.waitlist_position = _next_waitlist_position(locked)
        signup.status = SignupStatus.WAITLISTED
    else:
        signup.status = _decide_signup_status(locked, result)
        signup.waitlist_position = None
        _roster_add_if_joins(signup)
    signup.commitment = Commitment.MAIN
    stamped = stamp_eligibility(signup, result)
    signup.save(
        update_fields=[
            "status",
            "waitlist_position",
            "commitment",
            *stamped,
            *_reinstate_restamp(signup, restamp),
            "updated_at",
        ]
    )
    _record_reinstated(
        signup, before, event=locked, actor=actor, check=None, reason=reason
    )
    invalidate_after_commit(signup, event)
    transaction.on_commit(lambda: notify_signup_changed(event))
    return signup


def _reinstate_restamp_reason(
    signup: EventSignup, event: Event, *, for_staff_placement: bool, waitlisted: bool
) -> str | None:
    """Why a reinstated row goes to the back of the line, or None to keep its place."""
    if signup.first_signed_up_at is None:
        return "bare_decline"
    if not for_staff_placement:
        return "member_reinstate" if forfeits_on_withdraw(event) else None
    return "staff_reinstate" if waitlisted else None


def _reinstate_restamp(signup: EventSignup, reason: str | None) -> list[str]:
    if reason is None:
        return []
    fields = restamp_to_back(signup, reason=reason)
    if signup.first_signed_up_at is None:
        fields += start_first_fields(signup)
    return fields


def _record_reinstated(
    signup: EventSignup,
    before: SignupSnapshot,
    *,
    event: Event,
    actor: SignupActor,
    check: ReadyCheck | None,
    reason: str,
) -> None:
    _record_leaf(
        signup,
        event=event,
        actor=actor,
        action=SignupAction.REINSTATED,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
        correlation_id=f"rc{check.pk}:reinstate" if check is not None else "",
    )


VOID_NOT_REMOVED_MESSAGE = "Only withdrawn or rejected signups can be voided."
VOID_NO_HISTORY_MESSAGE = "This withdrawal has no recorded place to restore."
VOIDABLE_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.CANCELLED, SignupStatus.REJECTED}
)
VOIDABLE_EVENT_STATES: frozenset[str] = frozenset(
    {EventState.SIGNUPS_OPEN, EventState.ROLL_CALL}
)
VOID_OVER_CAPACITY_MESSAGE = (
    "Event is at capacity; restoring seats this member over capacity."
)
RESTORE_OVER_CAPACITY_MESSAGE = (
    "Event is at capacity; use Void withdrawal to restore this member over capacity."
)
_STAFF_SEATED_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.APPROVED, SignupStatus.CONFIRMED}
)


def _over_capacity_violation(event: Event) -> Violation:
    return Violation(
        code="over_capacity",
        rule="capacity",
        category="seating",
        message=VOID_OVER_CAPACITY_MESSAGE,
        params={"capacity": event.max_players, "seated": count_seats(event)},
    )


def _void_violations(event: Event, snap: SignupSnapshot) -> list[Violation]:
    if snap.status in seat_holding_statuses(event) and not has_free_seat(event):
        return [_over_capacity_violation(event)]
    return []


def _check_void_overrides(
    signup: EventSignup,
    event: Event,
    snap: SignupSnapshot,
    *,
    acknowledged_codes: Collection[str],
    reason: str,
) -> list[str]:
    try:
        return check_overrides(
            _void_violations(event, snap),
            org_settings=org_override_settings(event.organization_id),
            acknowledged=acknowledged_codes,
            reason=reason,
        )
    except OverrideRequired as exc:
        log.info(
            "void_override_required",
            system="events",
            subsystem="void",
            signup_id=signup.pk,
            event_id=event.pk,
            codes=[v.code for v in exc.violations],
            blocked=exc.blocked,
        )
        raise


def _restored_eligibility(signup: EventSignup, event: Event) -> list[str]:
    if signup.status in _STAFF_SEATED_STATUSES:
        return clear_eligibility(signup)
    return stamp_eligibility(
        signup, evaluate_signup(event, signup.user, for_staff_placement=True)
    )


class _VoidDelegation(Enum):
    NONE = "none"
    VOID = "void"
    OVER_CAPACITY = "over_capacity"


def _void_delegation(
    signup: EventSignup, *, for_staff_placement: bool
) -> _VoidDelegation:
    if not for_staff_placement:
        return _VoidDelegation.NONE
    locked = lock_event(signup.event)
    voided = latest_restorable_withdrawal(signup)
    if voided is None:
        return _VoidDelegation.NONE
    if _void_violations(locked, SignupSnapshot.model_validate(voided.before)):
        return _VoidDelegation.OVER_CAPACITY
    return _VoidDelegation.VOID


def _voided_extra(voided: SignupLedgerEntry) -> dict[str, Any]:
    carried = {
        key: value
        for key, value in ((voided.before or {}).get("extra") or {}).items()
        if key != "staff_power"
    }
    return {**carried, "voided_entry_id": voided.pk}


@transaction.atomic
def void_withdrawal(
    signup: EventSignup,
    *,
    actor: SignupActor,
    reason: str = "",
    acknowledged_codes: Collection[str] = (),
) -> EventSignup:
    """Restore a removed signup to the exact place its latest withdrawal,
    decline or rejection took it from."""
    locked = lock_event(signup.event)
    signup.refresh_from_db(
        from_queryset=EventSignup.objects.select_for_update()
        .nocache()
        .select_related("event", "user__base_profile")
    )
    if locked.state not in VOIDABLE_EVENT_STATES:
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    if signup.status not in VOIDABLE_STATUSES:
        raise ValueError(VOID_NOT_REMOVED_MESSAGE)
    voided = latest_restorable_withdrawal(signup)
    if voided is None:
        raise ValueError(VOID_NO_HISTORY_MESSAGE)
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.VOIDED_WITHDRAWAL, reason=reason
    )
    before = _ranked_snapshot(signup)
    snap = SignupSnapshot.model_validate(voided.before)
    overridden = _check_void_overrides(
        signup, locked, snap, acknowledged_codes=acknowledged_codes, reason=reason
    )
    check = live_ready_check(locked, lock=True)

    restore_place(signup, snap)
    signup.waitlist_position = (
        _next_waitlist_position(locked)
        if signup.status == SignupStatus.WAITLISTED
        else None
    )
    eligibility = _restored_eligibility(signup, locked)
    signup.save(update_fields=["waitlist_position", *eligibility, "updated_at"])
    _roster_add_if_joins(signup)
    if check is not None and signup.status in seat_holding_statuses(locked):
        check.entries.filter(
            signup_id=signup.pk, state=ReadyCheckEntryState.DROPPED
        ).update(state=ReadyCheckEntryState.EXCUSED)

    void_entry = _record_leaf(
        signup,
        event=locked,
        actor=actor,
        action=SignupAction.VOIDED_WITHDRAWAL,
        before=before,
        after=snapshot(
            signup,
            extra=_voided_extra(voided),
            waitlist_rank=waitlist_rank(signup),
        ),
        reason=reason,
        rules_overridden=overridden,
        caused_by=voided,
        correlation_id=f"rc{check.pk}:void" if check is not None else "",
    )
    enrol_signup_if_live(signup, actor=actor)
    promoted = _promote_from_waitlist(locked, cause=void_entry)
    if any(p.pk == signup.pk for p in promoted):
        _reread_signup(signup)
    invalidate_after_commit(signup, locked)
    transaction.on_commit(lambda: notify_signup_changed(locked))
    signup_id, event_id, voided_id = signup.pk, locked.pk, voided.pk
    restored_status = str(snap.status)
    transaction.on_commit(
        lambda: log.info(
            "signup_withdrawal_voided",
            system="events",
            subsystem="void",
            signup_id=signup_id,
            event_id=event_id,
            voided_entry_id=voided_id,
            restored_status=restored_status,
            overridden=overridden,
        )
    )
    return signup


TRANSFER_EVENT_STATES: frozenset[str] = frozenset(
    {EventState.SIGNUPS_OPEN, EventState.ROLL_CALL}
)


@dataclass(frozen=True)
class SpotTransferResult:
    mode: Literal["transfer", "swap"]
    giver: EventSignup
    recipient: EventSignup
    correlation_id: str


_PLACE_CLASS: dict[str, int] = {
    SignupStatus.APPROVED: 0,
    SignupStatus.CONFIRMED: 0,
    SignupStatus.RSVP: 1,
    SignupStatus.PENDING_APPROVAL: 1,
    SignupStatus.WAITLISTED: 2,
    SignupStatus.TENTATIVE: 3,
}
_UNPLACED_CLASS = 4
_UNSEQUENCED = sys.maxsize
_SEAT_STATUS_ORDER: tuple[str, ...] = (
    SignupStatus.RSVP,
    SignupStatus.PENDING_APPROVAL,
    SignupStatus.APPROVED,
    SignupStatus.CONFIRMED,
)
_MEMBER_OPAQUE_REASON_CODES: frozenset[str] = frozenset(
    {ReasonCode.CONDUCT_BELOW_THRESHOLD}
)
_MEMBER_GENERIC_REASON: dict[str, Any] = {
    "code": "recipient_ineligible",
    "severity": str(Severity.BLOCK),
    "rule": "eligibility",
    "message": "Not eligible for this event",
    "fix": None,
    "params": {},
}
# The giver sees the recipient's reasons: drop params that describe the
# recipient's own profile (their MMR, their rank type).
_MEMBER_PRIVATE_PARAMS: frozenset[str] = frozenset({"mmr", "rank_status"})


def _place_rank(signup: EventSignup) -> tuple[int, int, int]:
    return (
        _PLACE_CLASS.get(signup.status, _UNPLACED_CLASS),
        _UNSEQUENCED if signup.line_seq is None else signup.line_seq,
        signup.pk,
    )


def _member_status_cap(giver_status: str, decided: str) -> str:
    if giver_status not in _SEAT_STATUS_ORDER or decided not in _SEAT_STATUS_ORDER:
        return giver_status
    return min(giver_status, decided, key=_SEAT_STATUS_ORDER.index)


def _seat_status_above(status: str, other: str) -> bool:
    if status not in _SEAT_STATUS_ORDER or other not in _SEAT_STATUS_ORDER:
        return False
    return _SEAT_STATUS_ORDER.index(status) > _SEAT_STATUS_ORDER.index(other)


def _member_safe_reasons(
    result: EligibilityResult, *, opaque: bool = False
) -> list[dict[str, Any]]:
    """Reasons a member may see about someone else. Opaque reasons (conduct,
    and non-membership via ``opaque``) collapse into one trailing generic
    entry, so neither can be told apart from the other."""
    out: list[dict[str, Any]] = []
    for reason in result.reasons:
        if reason.code in _MEMBER_OPAQUE_REASON_CODES:
            opaque = True
            continue
        entry = reason.as_dict()
        entry["params"] = {
            k: v for k, v in entry["params"].items() if k not in _MEMBER_PRIVATE_PARAMS
        }
        if entry not in out:
            out.append(entry)
    if opaque:
        out.append(dict(_MEMBER_GENERIC_REASON, params={}))
    return out


_STAFF_REMOVED_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.REJECTED, SignupStatus.DROPPED}
)
_PROBE_REFUSAL_CODES: frozenset[str] = frozenset(
    {"recipient_ineligible", "not_org_member"}
)
TRANSFER_REFUSAL_MESSAGES: dict[str, str] = {
    "transfer_disabled": "Spot transfer is not enabled for this event.",
    "user_signups_disabled": (
        "Self sign-ups are disabled for this event; ask an organizer to move places."
    ),
    "event_state": (
        "Places can only be transferred while signups are open or during roll call."
    ),
    "ready_check_held": "The ready check is paused; resume it to transfer places.",
    "giver_not_active": "This signup no longer holds a place.",
    "same_user": "A place can't be transferred to the member who holds it.",
    "recipient_not_found": "That member could not be found.",
    "recipient_removed": "Staff removed that member from this event.",
    "commitment_mismatch": "Main and Maybe places can't be swapped.",
    "swap_would_demote_recipient": (
        "You can only swap with someone whose place is behind yours"
    ),
    "gate_distance": "That place is too far from this one to transfer.",
    "not_org_member": "That member is not part of this organization.",
    "recipient_ineligible": "That member is not eligible for this event.",
}


def _refuse_transfer(
    code: str,
    *,
    event: Event,
    actor: SignupActor,
    recipient_user: CustomUser,
    reasons: Sequence[dict[str, Any]] = (),
    shown_code: str | None = None,
) -> SpotTransferRefused:
    emit = log.warning if code in _PROBE_REFUSAL_CODES else log.info
    emit(
        "signup_spot_transfer_refused",
        system="events",
        subsystem="line",
        event_id=event.pk,
        code=code,
        caller_user_id=actor.user.pk if actor.user is not None else None,
        recipient_user_id=recipient_user.pk,
    )
    shown_code = shown_code or code
    return SpotTransferRefused(
        shown_code, TRANSFER_REFUSAL_MESSAGES[shown_code], reasons
    )


def _lock_transfer_rows(
    locked: Event, giver: EventSignup, recipient_user: CustomUser
) -> tuple[EventSignup | None, EventSignup | None]:
    held_pk = (
        EventSignup.objects.nocache()
        .filter(event=locked, user=recipient_user)
        .values_list("pk", flat=True)
        .first()
    )
    pks = {giver.pk} if held_pk is None else {giver.pk, held_pk}
    rows = {
        row.pk: row
        for row in EventSignup.objects.select_for_update()
        .nocache()
        .select_related("user__base_profile")
        .filter(pk__in=pks)
        .order_by("pk")
    }
    for row in rows.values():
        row.event = locked
    return rows.get(giver.pk), None if held_pk is None else rows.get(held_pk)


def _transfer_guard(
    event: Event,
    giver: EventSignup,
    target: EventSignup,
    recipient_user: CustomUser,
    *,
    check: ReadyCheck | None,
    is_staff: bool,
    swap: bool,
) -> str | None:
    if not event.allow_spot_transfer:
        return "transfer_disabled"
    if event.state not in TRANSFER_EVENT_STATES:
        return "event_state"
    if not is_staff and not event.allow_user_signups:
        return "user_signups_disabled"
    if check is not None and check.phase == ReadyCheckPhase.HELD:
        return "ready_check_held"
    if giver.status in REMOVED_SIGNUP_STATUSES:
        return "giver_not_active"
    if giver.user_id == recipient_user.pk:
        return "same_user"
    if not is_staff and target.status in _STAFF_REMOVED_STATUSES:
        return "recipient_removed"
    if swap and (giver.status == SignupStatus.TENTATIVE) != (
        target.status == SignupStatus.TENTATIVE
    ):
        return "commitment_mismatch"
    if (
        swap
        and not is_staff
        and (
            _place_rank(giver) >= _place_rank(target)
            or _seat_status_above(target.status, giver.status)
        )
    ):
        return "swap_would_demote_recipient"
    if not same_gate_distance(giver, target):
        return "gate_distance"
    return None


def _is_org_member(event: Event, user: CustomUser) -> bool:
    return (
        event.organization_id is None
        or OrgUser.objects.nocache()
        .filter(user=user, organization_id=event.organization_id)
        .exists()
    )


def _member_recipient_eligibility(
    event: Event, giver: EventSignup, recipient_user: CustomUser, actor: SignupActor
) -> EligibilityResult:
    is_member = _is_org_member(event, recipient_user)
    result = evaluate_signup(
        event, recipient_user, intent=giver.commitment, actor=actor.user
    )
    if not is_member or not result.clean:
        raise _refuse_transfer(
            "recipient_ineligible" if is_member else "not_org_member",
            event=event,
            actor=actor,
            recipient_user=recipient_user,
            reasons=_member_safe_reasons(result, opaque=not is_member),
            shown_code="recipient_ineligible",
        )
    return result


def _require_transfer_reason(
    event: Event,
    giver: EventSignup,
    target: EventSignup,
    *,
    actor: SignupActor,
    actions: tuple[SignupAction, SignupAction],
    reason: str,
) -> str:
    sides = (
        (giver.user_id, actions[0], giver.status),
        (target.user_id, actions[1], target.status if target.pk is not None else None),
    )
    for subject_id, action, from_status in sides:
        reason = require_staff_reason(
            event_id=event.pk,
            policy=event.staff_reason_policy,
            actor=actor,
            subject_id=subject_id,
            action=action,
            from_status=from_status,
            reason=reason,
        )
    return reason


def _gains_seat_status(status: str, held: str) -> bool:
    return status in _SEAT_STATUS_ORDER and (
        held not in _SEAT_STATUS_ORDER or _seat_status_above(status, held)
    )


def _eligibility_violations(
    result: EligibilityResult, *, prefix: str = ""
) -> list[Violation]:
    return [
        Violation(
            code=str(r.code),
            rule=r.rule,
            message=f"{prefix}{r.message}",
            category="eligibility",
            params=dict(r.params),
        )
        for r in result.reasons
    ]


def _violation_codes(violations: Sequence[Violation]) -> list[str]:
    return list(dict.fromkeys(v.code for v in violations))


def _staff_transfer_overrides(
    event: Event,
    giver: EventSignup,
    recipient_user: CustomUser,
    *,
    giver_status: str | None,
    actor: SignupActor,
    acknowledged: Collection[str],
    reason: str,
) -> tuple[list[str], list[str]]:
    is_member = _is_org_member(event, recipient_user)
    recipient_violations = (
        []
        if is_member
        else [
            Violation(
                code="not_org_member",
                rule="membership",
                category="eligibility",
                message="Not a member of this organization",
            )
        ]
    )
    recipient_violations += _eligibility_violations(
        evaluate_signup(
            event,
            recipient_user,
            intent=giver.commitment,
            actor=actor.user,
            for_staff_placement=True,
        )
    )
    giver_violations = (
        _eligibility_violations(
            evaluate_signup(
                event,
                giver.user,
                intent=giver.commitment,
                actor=actor.user,
                for_staff_placement=True,
            ),
            prefix="Giver: ",
        )
        if giver_status is not None and _gains_seat_status(giver_status, giver.status)
        else []
    )
    try:
        check_overrides(
            recipient_violations + giver_violations,
            org_settings=org_override_settings(event.organization_id),
            acknowledged=acknowledged,
            reason=reason,
        )
    except OverrideRequired as exc:
        log.info(
            "spot_transfer_override_required",
            system="events",
            subsystem="line",
            event_id=event.pk,
            giver_signup_id=giver.pk,
            recipient_user_id=recipient_user.pk,
            codes=[v.code for v in exc.violations],
            blocked=exc.blocked,
        )
        raise
    if not is_member:
        resolve_or_create_org_user(recipient_user, event.organization)
    return _violation_codes(giver_violations), _violation_codes(recipient_violations)


def _hand_over_place(
    event: Event, giver: EventSignup, target: EventSignup, status: str
) -> None:
    target.status = status
    target.line_seq = giver.line_seq
    target.signed_up_at = giver.signed_up_at
    target.waitlist_position = giver.waitlist_position
    target.commitment = (
        Commitment.MAYBE if status == SignupStatus.TENTATIVE else Commitment.MAIN
    )
    eligibility = _restored_eligibility(target, event)
    if target.pk is None:
        target.first_signed_up_at = timezone.now()
        target.save()
    else:
        target.save(
            update_fields=[
                "status",
                "line_seq",
                "signed_up_at",
                "waitlist_position",
                "commitment",
                *eligibility,
                "updated_at",
            ]
        )
    giver.status = SignupStatus.CANCELLED
    giver.waitlist_position = None
    restamped = restamp_to_back(giver, reason="transferred_out")
    giver.save(update_fields=["status", "waitlist_position", *restamped, "updated_at"])


def _swap_held_places(
    event: Event,
    giver: EventSignup,
    target: EventSignup,
    *,
    giver_status: str,
    target_status: str,
) -> None:
    swap_places(giver, target)
    giver.waitlist_position, target.waitlist_position = (
        target.waitlist_position,
        giver.waitlist_position,
    )
    giver.status, target.status = giver_status, target_status
    for row in (giver, target):
        eligibility = _restored_eligibility(row, event)
        row.save(
            update_fields=["status", "waitlist_position", *eligibility, "updated_at"]
        )


_ROLL_CALL_SEATED: frozenset[str] = frozenset(
    {SignupStatus.APPROVED, SignupStatus.CONFIRMED}
)


def _roll_call_seat_status(
    check: ReadyCheck | None, row: EventSignup, status: str
) -> str:
    if check is None or status not in _ROLL_CALL_SEATED:
        return status
    confirmed = (
        row.pk is not None and row.status == SignupStatus.CONFIRMED
    ) or check.entries.filter(
        user_id=row.user_id, state=ReadyCheckEntryState.CONFIRMED
    ).exists()
    return SignupStatus.CONFIRMED if confirmed else SignupStatus.APPROVED


def _counterparty_snapshot(signup: EventSignup, counterparty_id: int) -> SignupSnapshot:
    return snapshot(
        signup,
        extra={"counterparty_user_id": counterparty_id},
        waitlist_rank=waitlist_rank(signup),
    )


@transaction.atomic
def transfer_spot(
    giver: EventSignup,
    recipient_user: CustomUser,
    *,
    actor: SignupActor,
    reason: str = "",
    acknowledged: Collection[str] = (),
) -> SpotTransferResult:
    """Hand the giver's exact place in line to another member, or swap
    places when the recipient already holds one. Nobody else moves."""
    locked = lock_event(giver.event)
    found, held = _lock_transfer_rows(locked, giver, recipient_user)
    if found is None:
        raise _refuse_transfer(
            "giver_not_active", event=locked, actor=actor, recipient_user=recipient_user
        )
    giver = found
    is_staff = actor.role == ActorRole.STAFF
    swap = held is not None and held.status not in REMOVED_SIGNUP_STATUSES
    target = (
        held if held is not None else EventSignup(event=locked, user=recipient_user)
    )
    check = (
        live_ready_check(locked, lock=True)
        if locked.state == EventState.ROLL_CALL
        else None
    )
    code = _transfer_guard(
        locked,
        giver,
        target,
        recipient_user,
        check=check,
        is_staff=is_staff,
        swap=swap,
    )
    if code is not None:
        raise _refuse_transfer(
            code, event=locked, actor=actor, recipient_user=recipient_user
        )

    mode: Literal["transfer", "swap"] = "swap" if swap else "transfer"
    giver_action, target_action = (
        (SignupAction.SWAPPED, SignupAction.SWAPPED)
        if swap
        else (SignupAction.TRANSFERRED_OUT, SignupAction.TRANSFERRED_IN)
    )
    reason = _require_transfer_reason(
        locked,
        giver,
        target,
        actor=actor,
        actions=(giver_action, target_action),
        reason=reason,
    )
    giver_overridden: list[str] = []
    target_overridden: list[str] = []
    if is_staff:
        giver_overridden, target_overridden = _staff_transfer_overrides(
            locked,
            giver,
            recipient_user,
            giver_status=target.status if swap else None,
            actor=actor,
            acknowledged=acknowledged,
            reason=reason,
        )
        status = giver.status
    else:
        result = _member_recipient_eligibility(locked, giver, recipient_user, actor)
        status = _member_status_cap(giver.status, _decide_signup_status(locked, result))
        if swap and _seat_status_above(target.status, status):
            status = target.status
    giver_status = _roll_call_seat_status(check, giver, target.status)
    status = _roll_call_seat_status(check, target, status)
    correlation_id = f"xfer:{uuid4().hex}"

    giver_before = _ranked_snapshot(giver)
    target_before = _ranked_snapshot(target) if target.pk is not None else None
    was_seated = {
        row.pk: row.status in _STAFF_SEATED_STATUSES
        for row in (giver, target)
        if row.pk is not None
    }
    if swap:
        _swap_held_places(
            locked, giver, target, giver_status=giver_status, target_status=status
        )
    else:
        _hand_over_place(locked, giver, target, status)
    for row in (giver, target):
        _roster_add_if_joins(row)
        _roster_remove_if_left(row)

    record_signup_change(
        event=locked,
        subject=giver.user,
        actor=actor,
        action=giver_action,
        signup=giver,
        before=giver_before,
        after=_counterparty_snapshot(giver, recipient_user.pk),
        reason=reason,
        rules_overridden=giver_overridden,
        correlation_id=correlation_id,
    )
    record_signup_change(
        event=locked,
        subject=recipient_user,
        actor=actor,
        action=target_action,
        signup=target,
        before=target_before,
        after=_counterparty_snapshot(target, giver.user_id),
        reason=reason,
        rules_overridden=target_overridden,
        correlation_id=correlation_id,
    )
    if check is not None:
        in_scope = scope_statuses(check_scope(check))
        seated = seat_holding_statuses(locked)
        for row in (giver, target):
            if row.status in seated:
                check.entries.filter(
                    signup_id=row.pk, state=ReadyCheckEntryState.DROPPED
                ).update(state=ReadyCheckEntryState.EXCUSED)
            if row.status in in_scope:
                enrol_signup_if_live(row, actor=actor)

    invalidate_after_commit(giver, target, locked)
    transaction.on_commit(lambda: notify_signup_changed(locked))
    for row in (giver, target):
        if row.status in _STAFF_SEATED_STATUSES and not was_seated.get(row.pk, False):
            user_pk = row.user_id
            transaction.on_commit(
                lambda user_pk=user_pk: notify_mark_interested(locked, user_pk)
            )
    context: dict[str, Any] = {
        "system": "events",
        "subsystem": "line",
        "event_id": locked.pk,
        "mode": mode,
        "giver_signup_id": giver.pk,
        "recipient_signup_id": target.pk,
        "correlation_id": correlation_id,
        "actor_role": str(actor.role),
    }
    transaction.on_commit(lambda: log.info("signup_spot_transferred", **context))
    return SpotTransferResult(
        mode=mode, giver=giver, recipient=target, correlation_id=correlation_id
    )


# ---------------------------------------------------------------------------
# Tournament lifecycle
# ---------------------------------------------------------------------------

LOBBY_CONFIG_FIELDS = [
    "game_mode",
    "custom_game_name",
    "captains_draft_time",
    "lobby_steam_league_id",
    # dota_lobby settings (DotaLobbyConfigMixin) and the event's password.
    "dota_lobby_mode",
    "dota_lobby_launch",
    "dota_lobby_region",
    "discord_send_lobby_info",
    "dota_lobby_password",
]

DISCORD_TOURNAMENT_CONFIG_FIELDS = [
    "auto_create_hero_drafts",
    "discord_send_draft_link",
    "discord_send_herodraft_link",
]

EVENT_DRAFT_OPTIONS_FIELDS: dict[str, str] = {
    "draft_timer_enabled": "timer_enabled",
    "draft_grace_time_ms": "grace_time_ms",
    "draft_reserve_time_ms": "reserve_time_ms",
    "draft_timeout_action": "timeout_action",
    "hero_timer_enabled": "hero_timer_enabled",
    "hero_grace_time_ms": "hero_grace_time_ms",
    "hero_reserve_time_ms": "hero_reserve_time_ms",
}


def event_draft_option_values(event: Event | EventRepeater) -> dict[str, Any]:
    return {field: getattr(event, field) for field in EVENT_DRAFT_OPTIONS_FIELDS}


def changed_draft_option_fields(
    before: dict[str, Any], event: Event | EventRepeater
) -> frozenset[str]:
    after = event_draft_option_values(event)
    return frozenset(f for f, v in after.items() if before.get(f) != v)


def apply_event_draft_options(
    event: Event, tournament: Tournament, fields: Collection[str] | None = None
) -> None:
    names = EVENT_DRAFT_OPTIONS_FIELDS if fields is None else fields
    data = {EVENT_DRAFT_OPTIONS_FIELDS[f]: getattr(event, f) for f in names}
    if data:
        apply_draft_options(tournament, data)


@transaction.atomic
def create_tournament_for_event(event: Event) -> Tournament:
    """Create a future Tournament from event template fields. Returns Tournament."""
    tournament = Tournament.objects.create(
        name=event.tournament_name,
        league=event.tournament_league,
        tournament_type=event.tournament_type,
        game_type=event.game_type,
        draft_type=event.draft_type,
        people_per_team=event.people_per_team,
        number_of_teams=event.number_of_teams,
        date_played=event.tournament_date or event.scheduled_at,
        timezone=event.timezone,
        game_mode=event.game_mode,
        custom_game_name=event.custom_game_name,
        captains_draft_time=event.captains_draft_time,
        lobby_steam_league_id=event.lobby_steam_league_id,
        auto_create_hero_drafts=event.auto_create_hero_drafts,
        discord_send_draft_link=event.discord_send_draft_link,
        discord_send_herodraft_link=event.discord_send_herodraft_link,
        dota_lobby_mode=event.dota_lobby_mode,
        dota_lobby_launch=event.dota_lobby_launch,
        dota_lobby_region=event.dota_lobby_region,
        discord_send_lobby_info=event.discord_send_lobby_info,
        dota_lobby_password=event.dota_lobby_password,
        state="future",
    )
    apply_event_draft_options(event, tournament)
    event.tournament = tournament
    event.save(update_fields=["tournament", "updated_at"])
    invalidate_after_commit(event)
    return tournament


def ensure_discord_event(event: Event) -> "DiscordEvent | None":
    """Auto-create a DiscordEvent row if the org has a discord_server_id.

    This ensures the Discord tab works immediately after event creation
    without waiting for celery tasks to run.
    """
    org = event.organization
    if not org or not org.discord_server_id:
        return None

    de, created = DiscordEvent.objects.get_or_create(
        event=event,
        defaults={"guild_id": org.discord_server_id},
    )
    if created:
        logger.info(
            "discord_event_auto_created",
            system="events",
            subsystem="services",
            event_id=event.pk,
            guild_id=str(org.discord_server_id),
        )
    return de


def add_user_to_tournament(event: Event, user: CustomUser) -> None:
    """Add a user to the event's linked future tournament."""
    if event.tournament and event.tournament.state == "future":
        event.tournament.users.add(user)
        invalidate_obj(event.tournament)


def remove_user_from_tournament(event: Event, user: CustomUser) -> None:
    """Remove a user from the event's linked future tournament."""
    if event.tournament and event.tournament.state == "future":
        event.tournament.users.remove(user)
        invalidate_obj(event.tournament)


def finalize_event_tournament(event: Event) -> None:
    """Transition linked tournament from future to in_progress."""
    if event.tournament and event.tournament.state == "future":
        event.tournament.state = "in_progress"
        event.tournament.save(update_fields=["state"])
        invalidate_obj(event.tournament)


def sync_tournament_from_event(
    event: Event, changed_draft_fields: Collection[str] = ()
) -> dict[str, Any]:
    """Cascade event config changes to linked Tournament.

    Only the draft option fields in ``changed_draft_fields`` reach the
    tournament's DraftOptions, so options edited on the tournament survive
    unrelated event saves.

    Returns dict with 'synced' (bool) and 'warning' (str or None).
    """
    if not event.tournament:
        return {"synced": False, "warning": None}

    state = event.tournament.state
    if state == "future":
        event.tournament.name = event.tournament_name
        event.tournament.league = event.tournament_league
        event.tournament.tournament_type = event.tournament_type
        event.tournament.game_type = event.game_type
        event.tournament.draft_type = event.draft_type
        event.tournament.people_per_team = event.people_per_team
        event.tournament.number_of_teams = event.number_of_teams
        event.tournament.date_played = event.tournament_date or event.scheduled_at
        event.tournament.timezone = event.timezone
        for field in LOBBY_CONFIG_FIELDS + DISCORD_TOURNAMENT_CONFIG_FIELDS:
            setattr(event.tournament, field, getattr(event, field))
        event.tournament.save()
        apply_event_draft_options(event, event.tournament, changed_draft_fields)
        invalidate_obj(event.tournament)
        return {"synced": True, "warning": None}
    elif state == "in_progress":
        warning = "Tournament is in progress. Changes were saved to the event but not applied to the active tournament."
        if push_lobby_password_to_tournament(event):
            warning += " The new lobby password applies to lobbies created from now on."
        return {"synced": False, "warning": warning}
    else:
        return {
            "synced": False,
            "warning": "Tournament has already completed. Changes were saved to the event only.",
        }


@transaction.atomic
def restart_event_tournament(
    event: Event, *, actor: CustomUser | None = None, can_reopen: bool = False
) -> Tournament:
    """Delete existing tournament, create fresh one, reopen signups.

    Re-adds the SIGNUPS_OPEN roster: CONFIRMED, plus APPROVED when roll call
    is disabled (same rule as approve_signup). A completed or cancelled event
    needs ``can_reopen`` and goes through reopen_event, which takes back the
    host and helper points.
    """
    event = Event.objects.nocache().select_for_update().get(pk=event.pk)
    if not event.tournament:
        raise ValueError("No tournament to restart.")
    cancel_ready_check(event, actor=_staff_or_system_actor(actor), reason="restarted")

    if event.state in EVENT_REOPEN_TRANSITIONS:
        if not can_reopen:
            raise ReopenNotPermitted(
                "Only an organization admin can restart a closed event."
            )
        if not reopen_event(event, actor=actor).reopened:
            raise ValueError("The event changed while restarting; try again.")
    elif event.state != EventState.SIGNUPS_OPEN:
        event.transition_state(
            EventState.SIGNUPS_OPEN, transitions=EVENT_RESTART_TRANSITIONS
        )

    old_tournament = event.tournament
    event.tournament = None
    event.save(update_fields=["tournament", "updated_at"])
    old_tournament.delete()

    create_tournament_for_event(event)
    return sync_event_roster(event, RosterPhase.SIGNUPS).tournament


@transaction.atomic
def sync_event_roster(
    event: Event, phase: RosterPhase | None = None
) -> RosterSyncResult:
    """Bring event.tournament.users in line with the roster rule for a phase.

    Creates the tournament if missing (#200). Adds every signup whose status
    joins the roster; removes signed-up users whose status left it, except
    members, captains and deputies of a team in the tournament, who are kept
    and reported. DROPPED players always leave. Users on the roster without a
    signup are left alone.
    Idempotent. M2M writes are not tracked by cacheops, so the tournament,
    the event and every touched user are invalidated on commit.
    """
    phase = phase or roster_phase(event)
    if event.tournament is None:
        create_tournament_for_event(event)
        event.refresh_from_db()
    tournament = event.tournament

    added = [
        signup.user
        for signup in EventSignup.objects.nocache()
        .filter(event=event, status__in=roster_statuses(event, phase))
        .select_related("user")
    ]
    tournament.users.add(*added)

    leaving = list(
        tournament.users.all()
        .nocache()
        .filter(
            event_signups__event=event,
            event_signups__status__in=leaving_statuses(event, phase),
        )
        .distinct()
    )
    team_bound = team_bound_user_pks(tournament) if leaving else set()
    kept_on_team = [user for user in leaving if user.pk in team_bound]
    removed = [user for user in leaving if user.pk not in team_bound]
    tournament.users.remove(*removed)
    for user in kept_on_team:
        _log_kept_on_team(event, tournament, user.pk, phase=str(phase))

    sync_fields: dict[str, object] = {
        "system": "events",
        "subsystem": "services",
        "event_id": event.pk,
        "tournament_id": tournament.pk,
        "phase": str(phase),
        "added_count": len(added),
        "removed_count": len(removed),
        "kept_on_team_count": len(kept_on_team),
    }
    if phase == RosterPhase.ROLL_CALL:
        log.info("event_roster_synced_on_roll_call", **sync_fields)
    else:
        log.info("event_tournament_roster_synced", **sync_fields)
    invalidate_after_commit(tournament, event, *added, *removed)
    return RosterSyncResult(
        tournament=tournament, added=added, removed=removed, kept_on_team=kept_on_team
    )


def ensure_tournament_with_signups(
    event: Event, phase: RosterPhase | None = None
) -> Tournament:
    """Self-heal before a tournament starts: create it if missing and sync its
    roster. Defaults to the start rule: starting from roll call rosters only
    confirmed players, because an approved player who never confirmed did not
    answer roll call; starting straight from signups rosters approved and
    confirmed players."""
    return sync_event_roster(event, phase or start_phase(event)).tournament


@transaction.atomic
def cancel_event(event: Event, *, actor: CustomUser | None, reason: str = "") -> Event:
    event = lock_event(event)
    if EventState.CANCELLED not in EVENT_STATE_TRANSITIONS.get(event.state, ()):
        event.transition_state(EventState.CANCELLED)
    signup_actor = _staff_or_system_actor(actor)
    signups = [
        (signup, snapshot(signup))
        for signup in EventSignup.objects.nocache()
        .filter(event=event)
        .exclude(status__in=REMOVED_SIGNUP_STATUSES)
        .select_related("user__base_profile")
        .order_by("pk")
    ]
    cancel_ready_check(event, actor=signup_actor, reason="event_cancelled")
    if event.tournament:
        tournament = event.tournament
        event.tournament = None
        event.save(update_fields=["tournament", "updated_at"])
        tournament.delete()
    event.transition_state(EventState.CANCELLED)
    event.refresh_from_db(from_queryset=Event.objects.nocache().all())
    standing.on_event_closed(event, cancelled=True, source="cancel", actor=actor)
    for signup, before in signups:
        _reread_signup(signup)
        _record_leaf(
            signup,
            event=event,
            actor=signup_actor,
            action=SignupAction.EVENT_CANCELLED,
            before=before,
            reason=reason,
        )
    try:
        discord_event = event.discord_event
    except DiscordEvent.DoesNotExist:
        discord_event = None
    if discord_event is not None and discord_event.scheduled_event_id:
        guild_id = discord_event.guild_id
        scheduled_event_id = discord_event.scheduled_event_id
        transaction.on_commit(
            lambda: delete_discord_scheduled_event.delay(guild_id, scheduled_event_id)
        )
        # Clearing the id stops the 60s sync_discord_events resurrecting it.
        discord_event.scheduled_event_id = None
        discord_event.save(update_fields=["scheduled_event_id"])
        log.info(
            "event_cancel_discord_scheduled_event_deleted",
            system="events",
            subsystem="services",
            event_id=event.pk,
            guild_id=discord_event.guild_id,
        )
    return event


class SignupRecordsConflict(Exception):
    """Teardown refused: the event has signup ledger entries."""

    def __init__(self, count: int) -> None:
        super().__init__(f"Event has {count} signup records")
        self.count: int = count


class SignupRecordsPermissionError(PermissionError):
    """Only an organization admin may delete an event with signup records."""


def teardown_event(
    event: Event,
    *,
    actor: CustomUser | None = None,
    confirm_signup_records: bool = False,
) -> None:
    """Delete an event and everything Discord/tournament-related it owns.

    An event with signup ledger entries raises SignupRecordsConflict unless
    confirm_signup_records is set by an org admin actor; the ledger survives.

    Dispatches deletion of the live Discord scheduled event on commit, then
    removes the linked tournament, DiscordEvent (cascades to messages, logs,
    DMs) and legacy message logs, then the event row.
    Shared by EventViewSet (single delete), EventRepeaterViewSet (series delete)
    and sync_future_events' realign, so no path leaves ghost events behind.
    """

    with transaction.atomic():
        event = lock_event(event)
        count = SignupLedgerEntry.objects.filter(event_id=event.pk).count()
        if count:
            if not confirm_signup_records:
                raise SignupRecordsConflict(count)
            if actor is None or not has_org_admin_access(actor, event.organization):
                raise SignupRecordsPermissionError(event.pk)
        standing.on_event_deleted(event, actor=actor)
        invalidate_after_commit(event)
        if event.tournament:
            tournament = event.tournament
            event.tournament = None
            event.save(update_fields=["tournament", "updated_at"])
            tournament.delete()

        try:
            discord_event = event.discord_event
        except DiscordEvent.DoesNotExist:
            discord_event = None
        if discord_event is not None:
            if discord_event.scheduled_event_id:
                guild_id = discord_event.guild_id
                scheduled_event_id = discord_event.scheduled_event_id
                transaction.on_commit(
                    lambda: delete_discord_scheduled_event.delay(
                        guild_id, scheduled_event_id
                    )
                )
            discord_event.delete()

        DiscordMessageLog.objects.filter(
            source__in=["event_announcement", "event_notice"],
            source_id=event.pk,
        ).delete()

        event.delete()


def teardown_event_repeater(
    repeater: EventRepeater, *, actor: CustomUser | None = None
) -> None:
    """Delete a series after closing its still-active occurrences.

    Active occurrences with any signup or ledger history are cancelled and
    kept; empty ones are torn down so their live Discord scheduled events
    can't come back as ghosts. Completed, in-progress and cancelled
    occurrences stay. Retained rows get Event.event_repeater set to NULL.
    """
    active_states = [
        EventState.UPCOMING,
        EventState.SIGNUPS_OPEN,
        EventState.ROLL_CALL,
    ]
    with transaction.atomic():
        for event in list(
            repeater.events.filter(state__in=active_states).order_by("pk")
        ):
            locked = lock_event(event)
            if locked.state not in active_states:
                continue
            has_signups = EventSignup.objects.nocache().filter(event=locked).exists()
            if has_signups or _has_signup_records(locked.pk):
                cancel_event(locked, actor=actor)
            else:
                teardown_event(locked, actor=actor)
        repeater.delete()


def _has_signup_records(event_id: int) -> bool:
    return SignupLedgerEntry.objects.filter(event_id=event_id).exists()


# ---------------------------------------------------------------------------
# Lobby passwords
# ---------------------------------------------------------------------------
#
# One password per event, used by every lobby of every tournament of the
# event (lobby.passwords). A series holds the mode and, in fixed mode, the
# password; each event stores its effective password and copies it onto its
# tournament. A lobby keeps the password it was created with, so a change
# only affects lobbies created afterwards.


def is_registered_for_event(
    user: CustomUser | AnonymousUser | None, event: Event
) -> bool:
    """The user plays in the event: an accepted signup, or on a team roster.

    Accepted means APPROVED or CONFIRMED. rsvp, pending_approval,
    waitlisted, tentative, rejected and cancelled signups do not count.
    Rostered means a member or the captain of a team in the event's
    tournament.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    # nocache: a player just rejected or removed must lose access at once.
    if (
        EventSignup.objects.nocache()
        .filter(event=event, user=user, status__in=REGISTERED_SIGNUP_STATUSES)
        .exists()
    ):
        return True
    if event.tournament_id is None:
        return False
    return (
        Team.objects.nocache()
        .filter(tournament_id=event.tournament_id)
        .filter(models.Q(members=user) | models.Q(captain=user))
        .exists()
    )


def series_lobby_password(
    repeater: EventRepeater, previous_mode: str, previous_password: str
) -> str:
    """The password an on-schedule event gets from its series.

    Fixed: the series' password. Random: the event keeps its own generated
    password, and gets a new one when it had a fixed one (or none).
    """
    if repeater.dota_lobby_password_mode == PasswordMode.FIXED:
        return repeater.dota_lobby_password
    if previous_mode == PasswordMode.RANDOM and previous_password:
        return previous_password
    return generate_password()


def push_lobby_password_to_tournament(event: Event) -> bool:
    """Copy only the event's password to its tournament unless it is past.

    sync_tournament_from_event copies everything to a future tournament; this
    also reaches an in-progress one, whose next lobbies must use the new
    password. Returns whether the tournament changed.
    """
    tournament = event.tournament
    if tournament is None:
        return False
    # Decided by the database, not a possibly cached tournament.
    changed = (
        Tournament.objects.filter(pk=tournament.pk)
        .exclude(state="past")
        .exclude(dota_lobby_password=event.dota_lobby_password)
        .update(dota_lobby_password=event.dota_lobby_password)
    )
    if not changed:
        return False
    tournament.dota_lobby_password = event.dota_lobby_password
    invalidate_after_commit(tournament)
    return True


def log_lobby_password_changed(event: Event, reason: str) -> None:
    """Log that an event's lobby password changed. Never logs the value."""
    logger.info(
        "lobby_password_changed",
        system="events",
        subsystem="services",
        event_id=event.pk,
        mode=event.dota_lobby_password_mode,
        reason=reason,
    )


@transaction.atomic
def regenerate_event_lobby_password(event: Event) -> Event:
    """Give a random-mode event a new password (and its tournament)."""
    if event.dota_lobby_password_mode != PasswordMode.RANDOM:
        raise ValueError("Only a random lobby password can be regenerated.")
    event.dota_lobby_password = generate_password()
    event.save(update_fields=["dota_lobby_password", "updated_at"])
    push_lobby_password_to_tournament(event)
    invalidate_after_commit(event)
    log_lobby_password_changed(event, "regenerated")
    return event


# ---------------------------------------------------------------------------
# Event generation
# ---------------------------------------------------------------------------

TOURNAMENT_TEMPLATE_FIELDS = [
    f.name for f in TournamentTemplateMixin._meta.get_fields() if hasattr(f, "column")
]
EVENT_CONFIG_FIELDS = [
    f.name for f in EventConfigMixin._meta.get_fields() if hasattr(f, "column")
]
DISCORD_CONFIG_FIELDS = [
    f.name for f in DiscordEventConfigMixin._meta.get_fields() if hasattr(f, "column")
]
DISCORD_TOURNAMENT_TEMPLATE_FIELDS = [
    f.name
    for f in DiscordTournamentConfigMixin._meta.get_fields()
    if hasattr(f, "column")
]
# Includes dota_lobby_password_mode but not the password itself, which
# series_lobby_password resolves.
DOTA_LOBBY_CONFIG_FIELDS = [
    f.name for f in DotaLobbyConfigMixin._meta.get_fields() if hasattr(f, "column")
]
REPEATER_CREATE_COPY_FIELDS = (
    TOURNAMENT_TEMPLATE_FIELDS
    + EVENT_CONFIG_FIELDS
    + DISCORD_CONFIG_FIELDS
    + DISCORD_TOURNAMENT_TEMPLATE_FIELDS
    + DOTA_LOBBY_CONFIG_FIELDS
)


def _python_weekday(sunday_zero_dow: int) -> int:
    """Convert Sunday=0 day-of-week to Python's datetime.weekday() (Monday=0).

    EventRepeater.day_of_week uses the JS/frontend convention (Sunday=0..Saturday=6)
    to match `DAY_LABELS` in frontend/app/components/events/schemas.ts. Python's
    `date.weekday()` returns Monday=0..Sunday=6, so we shift by one.
    """
    return (sunday_zero_dow - 1) % 7


def _get_next_occurrences(
    repeater: EventRepeater, from_date: datetime.date, to_date: datetime.date
) -> list[datetime.datetime]:
    """Calculate next occurrence datetimes for a repeater within a date range."""
    tz_info = ZoneInfo(repeater.timezone)
    occurrences = []
    end = to_date
    if repeater.ends_at:
        end = min(end, repeater.ends_at)

    if repeater.frequency == RepeatFrequency.DAILY:
        current = max(from_date, repeater.starts_at)
        while current <= end:
            dt = datetime.datetime.combine(
                current, repeater.time_of_day, tzinfo=tz_info
            )
            occurrences.append(dt)
            current += timedelta(days=1)

    elif repeater.frequency in (
        RepeatFrequency.WEEKLY,
        RepeatFrequency.EVERY_TWO_WEEKS,
    ):
        step = 7 if repeater.frequency == RepeatFrequency.WEEKLY else 14
        target_weekday = _python_weekday(repeater.day_of_week)
        current = max(from_date, repeater.starts_at)
        while current.weekday() != target_weekday:
            current += timedelta(days=1)
        while current <= end:
            dt = datetime.datetime.combine(
                current, repeater.time_of_day, tzinfo=tz_info
            )
            occurrences.append(dt)
            current += timedelta(days=step)

    elif repeater.frequency == RepeatFrequency.MONTHLY:
        target_day = repeater.starts_at.day
        current = max(from_date, repeater.starts_at)
        while current <= end:
            try:
                month_date = current.replace(day=target_day)
            except ValueError:
                last_day = calendar.monthrange(current.year, current.month)[1]
                month_date = current.replace(day=last_day)
            if from_date <= month_date <= end:
                dt = datetime.datetime.combine(
                    month_date, repeater.time_of_day, tzinfo=tz_info
                )
                occurrences.append(dt)
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1, day=1)
            else:
                current = current.replace(month=current.month + 1, day=1)

    return occurrences


def _copy_mixin_fields(
    source: models.Model, target: models.Model, field_names: list[str]
) -> None:
    """Copy mixin field values from source to target model instance."""
    for field_name in field_names:
        setattr(target, field_name, getattr(source, field_name))


def _today() -> datetime.date:
    """Return today's date. Extracted for testability."""
    return datetime.date.today()


def generate_events_for_repeater(repeater: EventRepeater) -> list[Event]:
    """Generate upcoming events for a repeater. Returns list of created Events."""
    today = _today()
    if not repeater_generates(repeater, today).would_send:
        return []

    to_date = today + timedelta(days=repeater.generate_days_ahead)
    occurrences = _get_next_occurrences(repeater, today, to_date)

    created_events = []
    for dt in occurrences:
        if Event.objects.filter(event_repeater=repeater, scheduled_at=dt).exists():
            continue
        event = Event(
            organization=repeater.organization,
            event_repeater=repeater,
            name=repeater.name,
            description=repeater.description,
            scheduled_at=dt,
            state=EventState.UPCOMING,
            created_by=repeater.created_by,
        )
        _copy_mixin_fields(repeater, event, REPEATER_CREATE_COPY_FIELDS)
        # The series' fixed password, or a new random one.
        event.dota_lobby_password = series_lobby_password(repeater, "", "")
        event.tournament_date = dt
        apply_signup_open_policy(event, timezone.now())
        event.save()
        create_tournament_for_event(event)
        ensure_discord_event(event)
        created_events.append(event)
        if repeater.discord_notify_new_events:
            notify_new_event(event)
        if event.discord_create_event:
            notify_create_discord_event(event)
    return created_events


class OccurrenceCollision(ValueError):
    """A requested one-off timestamp collides with an existing or generated occurrence."""


def off_schedule_collision(
    repeater: EventRepeater, scheduled_at: datetime.datetime
) -> str | None:
    """Why a one-off at `scheduled_at` would be rejected, or None when it is free."""
    if Event.objects.filter(
        event_repeater=repeater, scheduled_at=scheduled_at
    ).exists():
        return "An event in this series is already scheduled for that time."

    today = _today()
    horizon = max(
        scheduled_at.date(), today + timedelta(days=repeater.generate_days_ahead)
    )
    if scheduled_at in set(_get_next_occurrences(repeater, today, horizon)):
        return (
            "That time is a scheduled occurrence of this series. "
            "Pick a different time for a one-off event."
        )
    return None


def create_off_schedule_event(
    repeater: EventRepeater,
    *,
    scheduled_at: datetime.datetime,
    created_by: CustomUser | None,
    overrides: dict[str, Any] | None = None,
) -> Event:
    """Create a single event attached to `repeater` but outside its schedule.

    Mirrors generate_events_for_repeater for one caller-supplied instant. Not
    atomic, for the same reason: .delay() publishes to Redis immediately and the
    worker re-reads the row over the internal API, so an uncommitted event would
    be "not found". repeater.is_active is deliberately not checked — a paused
    series is a legitimate template.
    """
    collision = off_schedule_collision(repeater, scheduled_at)
    if collision is not None:
        raise OccurrenceCollision(collision)

    event = Event(
        organization=repeater.organization,
        event_repeater=repeater,
        name=repeater.name,
        description=repeater.description,
        scheduled_at=scheduled_at,
        state=EventState.UPCOMING,
        created_by=created_by,
        is_off_schedule=True,
    )
    _copy_mixin_fields(repeater, event, REPEATER_CREATE_COPY_FIELDS)
    event.dota_lobby_password = series_lobby_password(repeater, "", "")
    # Overrides win, the password included (OneOffEventCreateSerializer
    # validates it against the effective mode).
    for field_name, value in (overrides or {}).items():
        setattr(event, field_name, value)
    if event.dota_lobby_password_mode == PasswordMode.RANDOM and (
        "dota_lobby_password" not in (overrides or {})
    ):
        event.dota_lobby_password = ""  # generated by Event.save
    event.tournament_date = scheduled_at
    apply_signup_open_policy(event, timezone.now())
    event.save()

    create_tournament_for_event(event)
    ensure_discord_event(event)

    if repeater.discord_notify_new_events:
        notify_new_event(event)
    if event.discord_create_event:
        notify_create_discord_event(event)

    logger.info(
        "off_schedule_event_created",
        system="events",
        subsystem="services",
        repeater_id=repeater.pk,
        event_id=event.pk,
        scheduled_at=scheduled_at.isoformat(),
    )
    return event


SERIES_SHARED_FIELDS: tuple[str, ...] = ("name", "description")
REPEATER_SCHEDULE_FIELDS: tuple[str, ...] = (
    "day_of_week",
    "time_of_day",
    "timezone",
    "starts_at",
    "frequency",
    "is_active",
)
SERIES_CASCADE_CONFIG_FIELDS = [
    f for f in EVENT_CONFIG_FIELDS if f not in SIGNUP_OPEN_POLICY_FIELDS
]


def apply_repeater_config_to_event(repeater: EventRepeater, event: Event) -> None:
    """Copy the series config every cascade copies; the policy and password stay out."""
    for field_name in SERIES_SHARED_FIELDS:
        setattr(event, field_name, getattr(repeater, field_name))
    _copy_mixin_fields(repeater, event, TOURNAMENT_TEMPLATE_FIELDS)
    _copy_mixin_fields(repeater, event, SERIES_CASCADE_CONFIG_FIELDS)
    _copy_mixin_fields(repeater, event, DISCORD_CONFIG_FIELDS)
    _copy_mixin_fields(repeater, event, DOTA_LOBBY_CONFIG_FIELDS)


@transaction.atomic
def sync_future_events(
    repeater: EventRepeater,
    *,
    realign_schedule: bool = False,
    policy_changed: bool = False,
) -> list[Event]:
    """Propagate repeater changes to all upcoming events in the series.

    Only updates events that haven't progressed past 'upcoming' state
    (i.e. signups haven't opened yet), so in-progress events are untouched.

    If realign_schedule=True (caller detected a day_of_week / time_of_day /
    timezone / starts_at / frequency / is_active change), UPCOMING rows whose
    scheduled_at is no longer in the repeater's new occurrence set are torn
    down via teardown_event (so they can't leave ghost Discord scheduled
    events behind), and any new occurrences not already present are INSERTED
    via generate_events_for_repeater. This eliminates the duplicate-occurrence
    problem where the next hourly generation produced new rows at the
    new schedule alongside the stale ones. Realign is skipped entirely for an
    inactive series — a paused series generates nothing, so realigning would
    only delete its remaining rows.

    Events with is_off_schedule=True are never realigned and never receive the
    config cascade: they are one-offs the series only hosts.

    Returns the list of touched Event instances so callers can chain a
    single invalidate_after_commit at the end of the request.

    The field cascade iterates DISCORD_CONFIG_FIELDS, which is auto-built
    from DiscordEventConfigMixin._meta.get_fields(), so every reminder
    field defined on the mixin is automatically copied. The CI guardrail
    RegistryMixinCoverageTest enforces that registry fields stay on the
    mixin.

    The signup open policy is copied only when the series policy changed
    (policy_changed), which also recomputes signups_open_at (None for manual).
    A schedule move recomputes it from each event's own policy, skipping
    manual events, so a per-event policy or hand-set time survives unrelated
    edits.
    """
    if realign_schedule and repeater.is_active:
        # Compute the new occurrence set using the same helper that
        # generate_events_for_repeater uses — guarantees timestamp equality
        # between regenerated and pre-existing rows.
        today = _today()
        to_date = today + timedelta(days=repeater.generate_days_ahead)
        new_occurrences = set(_get_next_occurrences(repeater, today, to_date))

        # Ledger-bearing UPCOMING occurrences must survive realignment.
        doomed = (
            Event.objects.filter(
                event_repeater=repeater,
                state=EventState.UPCOMING,
            )
            .exclude(is_off_schedule=True)
            .exclude(scheduled_at__in=new_occurrences)
        )
        for event in list(doomed.order_by("pk")):
            with transaction.atomic():
                locked = lock_event(event)
                if (
                    locked.state != EventState.UPCOMING
                    or locked.is_off_schedule
                    or locked.event_repeater_id != repeater.pk
                    or locked.scheduled_at in new_occurrences
                ):
                    continue
                if _has_signup_records(locked.pk):
                    logger.info(
                        "realign_skipped_signup_records",
                        system="events",
                        subsystem="services",
                        event_id=locked.pk,
                        repeater_id=repeater.pk,
                    )
                    continue
                teardown_event(locked)

        # Generate any missing occurrences. The existing helper handles
        # the "row already exists" check via its pre-insert filter.
        generate_events_for_repeater(repeater)
    elif realign_schedule:
        logger.info(
            "realign_skipped_inactive_repeater",
            system="events",
            subsystem="services",
            repeater_id=repeater.pk,
        )

    future_events = list(
        Event.objects.filter(
            event_repeater=repeater,
            state=EventState.UPCOMING,
        )
        .exclude(is_off_schedule=True)
        .select_related("tournament")
    )
    update_fields = (
        list(SERIES_SHARED_FIELDS)
        + TOURNAMENT_TEMPLATE_FIELDS
        + SERIES_CASCADE_CONFIG_FIELDS
        + DISCORD_CONFIG_FIELDS
        + DOTA_LOBBY_CONFIG_FIELDS
        + ["dota_lobby_password"]
    )
    if policy_changed:
        update_fields += [*SIGNUP_OPEN_POLICY_FIELDS, "signups_open_at"]
    elif realign_schedule:
        update_fields.append("signups_open_at")
    now = timezone.now()
    for event in future_events:
        previous_password = event.dota_lobby_password
        previous_mode = event.dota_lobby_password_mode
        previous_draft_options = event_draft_option_values(event)
        apply_repeater_config_to_event(repeater, event)
        event.dota_lobby_password = series_lobby_password(
            repeater, previous_mode, previous_password
        )
        event.tournament_date = event.scheduled_at
        if policy_changed:
            _copy_mixin_fields(repeater, event, list(SIGNUP_OPEN_POLICY_FIELDS))
            apply_signup_open_policy(event, now)
        elif realign_schedule and event.signup_open_mode != SignupOpenMode.MANUAL:
            apply_signup_open_policy(event, now)
        event.save(update_fields=update_fields + ["tournament_date", "updated_at"])
        if event.dota_lobby_password != previous_password:
            log_lobby_password_changed(event, "series_cascade")
        sync_tournament_from_event(
            event, changed_draft_option_fields(previous_draft_options, event)
        )

    if future_events:
        invalidate_after_commit(*future_events)

    logger.info(
        "repeater_future_events_synced",
        system="events",
        subsystem="services",
        repeater_id=repeater.pk,
        count=len(future_events),
    )
    return future_events
