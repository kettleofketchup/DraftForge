"""Shared helpers for the Discord signup dispatcher and per-game providers.

Factored out of ``handlers.py`` so the thin dispatcher (``handlers.py``) and the
per-game handler providers (``events/discord/providers/``) share one copy of
org-user resolution, event loading, logging, the dedupe check, and the
direct-signup happy path.

Load-bearing invariant: every ``from events.signups.lifecycle import ...`` and
``from events.signups.admission import ...`` stays **function-local**. Both
modules reach ``events.discord(__init__) -> handlers`` (admission through its
creation leaves), so a top-level import here re-introduces the package cycle.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction

from app.models import CustomUser
from discordbot.models import DiscordEventLog
from events.constants import Commitment, SignupMeans, SignupStatus
from events.eligibility import (
    event_requires_friend_id,
    unconfirmed_notice,
    unmet_labels,
)
from events.eligibility.membership import membership_facts, requires_membership
from events.eligibility_contract.reasons import EligibilityResult
from events.eligibility_contract.schemas import SignupEventPresentation
from events.models import Event, EventSignup
from events.signups.gates import log_signup_refused
from events.signups.ledger import SignupActor, current_interaction_id
from notifications.renderers.rsvp import (
    event_url,
    reachability_check,
    uses_reachability_check,
)
from org.membership import resolve_or_create_org_user
from org.models import OrgUser
from telemetry.logging import get_logger
from user.models import PositionsModel

if TYPE_CHECKING:
    from events.signups.admission import SignupRefused

log = get_logger(__name__)


def _steam_friend_id_prefill(org_user: OrgUser) -> str:
    account_id = org_user.user.steam_account_id
    return "" if account_id is None else str(account_id)


def _log_interaction(
    event_id: int,
    action: str,
    discord_user_id: str = "",
    discord_username: str = "",
    success: bool = True,
    error_message: str = "",
) -> None:
    """Log a Discord interaction (best-effort; surface failures via structlog)."""
    try:
        DiscordEventLog.log_interaction(
            event_id, action, discord_user_id, discord_username, success, error_message
        )
    except Exception as e:
        log.error(
            "discord_event_log_write_failed",
            system="discord",
            subsystem="interaction",
            kind="interaction",
            action=action,
            event_id=event_id,
            error=str(e),
            exc_info=True,
        )


def _log_signup(
    event_id: int,
    action: str,
    discord_user_id: str = "",
    discord_username: str = "",
    success: bool = True,
    error_message: str = "",
) -> None:
    """Log a signup action (best-effort; surface failures via structlog)."""
    try:
        DiscordEventLog.log_signup(
            event_id, action, discord_user_id, discord_username, success, error_message
        )
    except Exception as e:
        log.error(
            "discord_event_log_write_failed",
            system="discord",
            subsystem="interaction",
            kind="signup",
            action=action,
            event_id=event_id,
            error=str(e),
            exc_info=True,
        )


def event_presentation(event: Event) -> SignupEventPresentation:
    return SignupEventPresentation(
        event_id=event.pk,
        title=event.name,
        url=event_url(event),
        reachability_check=uses_reachability_check(event),
        confirmation_note=reachability_check(event),
    )


def refusal_payload(
    event: Event, result: EligibilityResult, message: str
) -> dict[str, Any]:
    return {
        "action": "refused",
        "message": message,
        "event_id": event.pk,
        "event": event_presentation(event).model_dump(mode="json"),
        "reasons": result.as_dicts(),
    }


def refusal_response(event: Event, exc: SignupRefused) -> dict[str, Any]:
    return refusal_payload(event, exc.result, str(exc))


def _early_refusal(
    event: Event,
    discord_user_id: int | str,
    *,
    intent: Commitment,
    means: SignupMeans = SignupMeans.DISCORD_BUTTON,
    member_role_ids: Collection[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any] | None:
    """Event gates and membership: refusals knowable before resolving or
    creating an account. ``member_role_ids``/``guild_id`` come from the
    interaction."""
    # local: cycle: events.signups.admission -> creation -> events.discord
    from events.signups.admission import decide_before_account

    user = CustomUser.objects.nocache().filter(discordId=str(discord_user_id)).first()
    facts = (
        membership_facts(event, user, role_ids=member_role_ids, guild_id=guild_id)
        if requires_membership(event)
        else None
    )
    decision = decide_before_account(event, facts)
    if decision.admissible:
        return None
    result = decision.result
    log_signup_refused(
        event,
        result,
        intent=intent,
        user_id=user.pk if user else None,
        means=means,
        correlation_id=current_interaction_id(),
    )
    return refusal_payload(event, result, result.reasons[0].message)


def _preflight_refusal(
    event: Event, user: CustomUser, *, intent: Commitment
) -> dict[str, Any] | None:
    """Refuse blocking reasons before collecting a profile that cannot help."""
    # local: cycle: events.signups.admission -> creation -> events.discord
    from events.signups.admission import decide_signup

    existing = EventSignup.objects.nocache().filter(event=event, user=user).first()
    result = decide_signup(event, user, intent=intent, existing=existing).result
    if not result.blocking:
        return None
    actor = SignupActor.discord(user)
    log_signup_refused(
        event,
        result,
        intent=intent,
        user_id=user.pk,
        means=actor.means,
        correlation_id=actor.correlation_id,
    )
    return refusal_payload(event, result, result.blocking[0].message)


def _load_event(
    event_id: int,
    *,
    select_related: tuple[str, ...] = ("organization",),
) -> Event | None:
    """Load an Event with the given select_related, or None if it doesn't exist.

    Callers own the not-found response shape (it differs per endpoint).
    """
    try:
        return Event.objects.select_related(*select_related).get(pk=event_id)
    except Event.DoesNotExist:
        return None


def _discord_user(
    discord_user_id: str, discord_username: str | None, *, create: bool
) -> CustomUser | None:
    """The account linked to this Discord ID; with ``create`` also claim an
    unclaimed same-name account or create a phantom one.

    A button click only carries a Discord ID — it can't run the OAuth
    pipeline — so the phantom holds the signup until the person logs in, at
    which point the social-auth pipeline reclaims this exact row by discordId
    (see user/pipelines.py). The phantom is a normal, immediately-loginable
    account — no restrictions.
    """
    discord_id_str = str(discord_user_id)
    if not create:
        return CustomUser.objects.nocache().filter(discordId=discord_id_str).first()

    # 1) Primary: an account already linked to this Discord ID.
    user = CustomUser.objects.filter(discordId=discord_id_str).first()

    # 2) Discord usernames are globally unique, so an existing *unclaimed*
    #    account with this username is the same person. Claim it for this
    #    Discord ID instead of creating a duplicate (and instead of mangling
    #    the username, which would later collide when the OAuth login writes
    #    the real handle back in save_discord).
    if user is None and discord_username:
        candidate = CustomUser.objects.filter(username=discord_username).first()
        if candidate is not None and not candidate.discordId:
            candidate.discordId = discord_id_str
            try:
                with transaction.atomic():
                    candidate.save(update_fields=["discordId"])
                user = candidate
            except IntegrityError:
                # A concurrent click/login claimed this discordId first —
                # adopt that row instead of propagating a 500.
                user = CustomUser.objects.filter(discordId=discord_id_str).first()

    # 3) Otherwise create a fresh account keyed by the unique Discord handle.
    if user is None:
        username = discord_username or f"discord_{discord_id_str}"
        positions = PositionsModel.objects.create()
        new_user = CustomUser(
            username=username,
            discordId=discord_id_str,
            nickname=discord_username or username,
            positions=positions,
        )
        try:
            with transaction.atomic():
                new_user.save()
            user = new_user
        except IntegrityError:
            # Lost a race (a concurrent click or login created the row first),
            # rather than crash on the unique discordId/username constraint.
            positions.delete()
            user = CustomUser.objects.filter(discordId=discord_id_str).first()
            if user is None:
                # Handle is held by a different Discord identity (stale rename):
                # fall back to an id-based username, which is always unique.
                fallback_positions = PositionsModel.objects.create()
                user = CustomUser.objects.create(
                    username=f"discord_{discord_id_str}",
                    discordId=discord_id_str,
                    nickname=discord_username or f"discord_{discord_id_str}",
                    positions=fallback_positions,
                )
    return user


def _get_org_user(
    event: Event,
    discord_user_id: str,
    discord_username: str | None = None,
    *,
    create: bool | None = None,
) -> tuple[OrgUser | None, CustomUser | None]:
    """The event org's OrgUser and account for a Discord user.

    ``create=None`` lets the event decide: open events create the account
    and membership as needed; members-only events only look up, so call
    with ``create=True`` only after membership has been checked.

    Returns (org_user, user); either may be None when not creating.
    """
    if create is None:
        create = not requires_membership(event)
    user = _discord_user(discord_user_id, discord_username, create=create)
    if user is None:
        return None, None
    if not create:
        org_user = (
            OrgUser.objects.nocache()
            .filter(user=user, organization=event.organization)
            .first()
        )
        if org_user is not None:
            org_user.user = user
        return org_user, user
    return resolve_or_create_org_user(user, event.organization), user


def _existing_active_signup(event: Event, user: CustomUser) -> EventSignup | None:
    """Return a non-cancelled/rejected/tentative signup for this user, if any.

    Tentative can upgrade to a full signup, so it is excluded from the dedupe
    guard alongside cancelled/rejected.
    """
    return (
        EventSignup.objects.filter(event=event, user=user)
        .exclude(
            status__in=[
                SignupStatus.CANCELLED,
                SignupStatus.REJECTED,
                SignupStatus.TENTATIVE,
            ]
        )
        .first()
    )


def _direct_signup(event: Event, user: CustomUser) -> dict[str, Any]:
    """process_rsvp happy path: persist + log signup_persisted, return dict.

    Raises SignupRefused / ValueError so callers own failure handling.
    notify_signup_changed is dispatched by the creation leaf's on_commit hook —
    do NOT call it directly or the embed updates twice.
    """
    # local: cycle: events.signups.lifecycle -> events.discord -> _shared
    from events.signups.lifecycle import process_rsvp

    signup = process_rsvp(event, user, actor=SignupActor.discord(user))
    log.info(
        "signup_persisted",
        system="discord",
        subsystem="interaction",
        signup_id=signup.pk,
        signup_status=signup.status,
    )
    result: dict[str, Any] = {
        "action": "signed_up",
        "status": signup.status,
        "event_id": event.pk,
        "event": event_presentation(event).model_dump(mode="json"),
    }
    if signup.status == SignupStatus.PENDING_APPROVAL:
        result["unmet_labels"] = unmet_labels(signup.unmet_requirements)
        result["reasons"] = list(signup.eligibility_reasons or [])
    notice = friend_id_notice(event, user)
    if notice is not None:
        result["notice"] = notice
    return result


def friend_id_notice(event: Event, user: CustomUser) -> str | None:
    """The unconfirmed Friend ID notice, read from the stored outcome staff see."""
    if not event_requires_friend_id(event):
        return None
    row = CustomUser.objects.nocache().get(pk=user.pk)
    return unconfirmed_notice(row) if row.steam_account_unconfirmed else None


def _final_signup(
    event: Event,
    user: CustomUser,
    *,
    prepare: Callable[[], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Apply this request's profile writes and admit together.

    A refusal rolls back the writes made by ``prepare``; a dict returned by
    ``prepare`` ends the step without admitting. Other ValueErrors propagate.
    """
    # local: cycle: events.signups.admission -> creation -> events.discord
    from events.signups.admission import SignupRefused

    try:
        with transaction.atomic():
            if prepare is not None and (stop := prepare()) is not None:
                return stop
            return _direct_signup(event, user)
    except SignupRefused as exc:
        return refusal_response(event, exc)
