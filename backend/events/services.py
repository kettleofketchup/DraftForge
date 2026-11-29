import calendar
import datetime
from collections.abc import Collection, Sequence
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from django.db import models, transaction
from django.utils import timezone

from app.cache_utils import invalidate_after_commit, invalidate_obj
from app.models import CustomUser
from discordbot.models import DiscordEvent, DiscordMessageLog
from draft.services.team import apply_draft_options
from events import discord as events_discord
from events.constants import (
    EVENT_REOPEN_TRANSITIONS,
    EVENT_RESTART_TRANSITIONS,
    EVENT_STATE_TRANSITIONS,
    Commitment,
    EventState,
    RepeatFrequency,
    SignupAction,
    SignupOpenMode,
    SignupStatus,
    SignupType,
)
from events.discord import notify_create_discord_event, notify_new_event
from events.discord.gates import repeater_generates
from events.eligibility import (
    clear_eligibility,
    eligibility_values,
    evaluate_signup,
)
from events.lobby_password import (
    log_lobby_password_changed,
    push_lobby_password_to_tournament,
    series_lobby_password,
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
    SignupLedgerEntry,
    TournamentTemplateMixin,
)
from events.ready_check_constants import (
    DROPPED_SIGNUP_MESSAGE,
    REMOVED_SIGNUP_STATUSES,
    ReadyCheckEntryState,
)
from events.ready_check_core import (
    cancel_ready_check,
    enrol_signup_if_live,
    live_ready_check,
)
from events.reopen import ReopenNotPermitted, reopen_event
from events.roster import (
    RosterPhase,
    RosterSyncResult,
    _roster_add_if_joins,
    _roster_remove_if_left,
    leaving_statuses,
    roster_phase,
    roster_statuses,
    start_phase,
    team_bound_user_pks,
)
from events.schemas import SignupSnapshot
from events.signup_schedule import SIGNUP_OPEN_POLICY_FIELDS, apply_signup_open_policy
from events.signups.admission import NOT_ACCEPTING_MESSAGE, ensure_self_serve
from events.signups.capacity import (
    has_free_seat,
    lock_event,
    seat_holding_statuses,
)
from events.signups.ledger import (
    SignupActor,
    require_staff_reason,
    snapshot,
)
from events.signups.line import (
    forfeits_on_withdraw,
    restamp_to_back,
    restamps_on_switch,
    start_first_fields,
)
from events.signups.recording import (
    _by_member,
    _ranked_snapshot,
    _record_leaf,
    _require_reason,
    _staff_or_system_actor,
)
from events.signups.requirements import _decide_signup_status
from events.signups.reread import _reread_event, _reread_signup
from events.signups.waitlist import _next_waitlist_position, _promote_from_waitlist
from events.tasks import delete_discord_scheduled_event
from lobby.passwords import PasswordMode
from org.membership import resolve_or_create_org_user
from org.mmr import game_for_event
from org.mmr_official import apply_official_org_mmr
from org.permissions import has_org_admin_access
from org.standing import api as standing
from telemetry.logging import get_logger
from tournament.models import Tournament

if TYPE_CHECKING:
    from discordbot.models import DiscordEvent

logger = get_logger(__name__)
log = get_logger(__name__)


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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    if status in (SignupStatus.CONFIRMED, SignupStatus.APPROVED):
        transaction.on_commit(
            lambda: events_discord.notify_mark_interested(event, user.pk)
        )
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


@transaction.atomic
def process_rsvp(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
) -> EventSignup:
    """Public-path signup. Self-serve admission applies (events.signups.admission)."""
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
      - Self-serve admission applies (events.signups.admission).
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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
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
        transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    return existing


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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup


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
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup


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
