"""
Thin dispatcher for Discord button and modal handlers.

Called by discord.py View/Modal callbacks (discordbot/components/). These are
synchronous functions — the caller wraps them with sync_to_async. Each public
``handle_*`` keeps its EXACT name and ``/discord/...`` route binding
(internal_signup_views.py); the body loads the event, resolves the per-game
handler via ``get_signup_handler(event.game_type)`` (server truth), and
delegates. Return dicts with an 'action' key so the caller knows how to respond.

Shared helpers live in ``events/discord/_shared.py``; per-game logic lives in
``events/discord/providers/``. The ``events.signups.lifecycle ->
events.discord(__init__) -> handlers`` cycle stays broken by keeping every
``from events.signups.lifecycle import ...`` import function-local.
"""

from __future__ import annotations

from typing import Any

from structlog.contextvars import bind_contextvars

from app.cache_utils import invalidate_obj
from app.models import CustomUser
from events.constants import Commitment
from events.discord._shared import (
    _discord_user,
    _early_refusal,
    _final_signup,
    _get_org_user,
    _load_event,
    _log_interaction,
    _log_signup,
    _preflight_refusal,
    event_presentation,
    friend_id_notice,
    refusal_payload,
    refusal_response,
)
from events.discord.friend_id import (
    discord_friend_id_check,
    needs_modal_followup,
)
from events.discord.providers.dota import DotaHandler
from events.discord.providers.registry import SIGNUP_HANDLERS, get_signup_handler
from events.eligibility import FriendIdCheck, event_requires_friend_id
from events.eligibility.membership import membership_facts, requires_membership
from events.eligibility_contract.reasons import EligibilityResult
from events.models import RepeaterSubscription
from events.schemas import STALE_MODAL_MESSAGE
from events.signups.ledger import SignupActor
from org.display_names import org_display_name
from telemetry.logging import get_logger

log = get_logger(__name__)


def _dota_handler(event: Any, event_id: int, handler_name: str) -> DotaHandler | None:
    """Return the event's handler if it runs the Dota rank/position flow.

    The rank, position and screenshot endpoints exist only for Dota. For any
    other game this logs ``handler_not_applicable`` and returns None; each
    caller then returns its own endpoint-shaped "not applicable" payload.
    """
    handler = get_signup_handler(event.game_type)
    if isinstance(handler, DotaHandler):
        return handler
    log.warning(
        "handler_not_applicable",
        system="discord",
        subsystem="interaction",
        handler=handler_name,
        event_id=event_id,
        game_type=event.game_type,
    )
    return None


def handle_signup_button(
    event_id: int,
    discord_user_id: str,
    discord_username: str | None = None,
    deferred: bool = False,
    *,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any]:
    """Handle Sign Up button click. Returns action dict.

    The first, undeferred call never waits on Steam: when the stored Friend
    ID needs a lookup it returns ``confirm_signup`` and the bot defers and
    calls again with ``deferred=True``.
    """
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="signup_button",
    )

    event = _load_event(event_id, select_related=("organization", "event_repeater"))
    if event is None:
        return {"action": "error", "message": "Event not found."}

    refusal = _early_refusal(
        event,
        discord_user_id,
        intent=Commitment.MAIN,
        member_role_ids=member_role_ids,
        guild_id=guild_id,
    )
    if refusal is not None:
        return refusal

    # Membership (if any) passed above, so creating is safe.
    org_user, user = _get_org_user(
        event, discord_user_id, discord_username=discord_username, create=True
    )
    if org_user is not None:
        bind_contextvars(org_user_id=org_user.pk)
    if user is not None:
        bind_contextvars(user_id=user.pk)
    if not org_user:
        return {
            "action": "error",
            "message": "Could not create your account. Please try again.",
        }

    refusal = _preflight_refusal(event, user, intent=Commitment.MAIN)
    if refusal is not None:
        return refusal

    handler = get_signup_handler(event.game_type)

    if handler.profile_complete(org_user, event):
        check = discord_friend_id_check(
            None, user, event, handler="signup_button", network=deferred
        )
        if isinstance(check, dict):
            return check
        if check is FriendIdCheck.NEEDS_LOOKUP:
            return {"action": "confirm_signup"}
        try:
            result = _final_signup(event, user)
            _log_signup(
                event_id,
                "signup_direct" if result["action"] == "signed_up" else "signup_failed",
                discord_user_id,
                discord_username,
                success=result["action"] == "signed_up",
                error_message=result.get("message") or "",
            )
            # notify_signup_changed is dispatched by the creation leaf's
            # on_commit hook — do NOT call directly or the embed updates twice.
            return result
        except ValueError as e:
            log.warning(
                "signup_rejected",
                system="discord",
                subsystem="interaction",
                reason=str(e),
            )
            _log_signup(
                event_id,
                "signup_failed",
                discord_user_id,
                discord_username,
                success=False,
                error_message=str(e),
            )
            return {"action": "error", "message": str(e)}

    if user.steam_account_not_found and event_requires_friend_id(event):
        check = discord_friend_id_check(
            None, user, event, handler="signup_button", network=False
        )
        if isinstance(check, dict):
            return check
    if deferred:
        return needs_modal_followup(event, handler.prefill(org_user))
    _log_interaction(event_id, "signup_modal_opened", discord_user_id, discord_username)
    # Needs modal — return prefill data + typed per-game modal_config
    return {
        "action": "needs_modal",
        "game_type": event.game_type,
        "prefill": handler.prefill(org_user),
        "modal_config": handler.modal_config(event).model_dump(),
    }


def handle_signup_modal_submit(
    event_id: int,
    discord_user_id: str,
    *,
    values: dict,
    game_type: int | None = None,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any]:
    """Handle modal form submission. Delegates to the per-game handler.

    Dispatch resolves from ``event.game_type`` (server truth). ``game_type`` is
    the game the modal was built for when it opened; if the event's game
    changed since then the modal's fields no longer match the handler, so the
    submit is rejected with a "press Sign Up again" error instead of feeding
    one game's values to another game's handler.

    ``None`` means the modal came from the fallback provider (a game with no
    dedicated handler). It is accepted only while the event still resolves to
    the fallback handler; once the event belongs to a registered game, the
    fallback modal's fields are stale and the submit is rejected the same way.
    """
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="signup_modal_submit",
    )

    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Event not found."}

    refusal = _early_refusal(
        event,
        discord_user_id,
        intent=Commitment.MAIN,
        member_role_ids=member_role_ids,
        guild_id=guild_id,
    )
    if refusal is not None:
        return refusal

    org_user, user = _get_org_user(event, discord_user_id, create=True)
    if org_user is not None:
        bind_contextvars(org_user_id=org_user.pk)
    if user is not None:
        bind_contextvars(user_id=user.pk)
    if not org_user:
        return {"action": "error", "message": "User not found."}

    if game_type is None:
        stale = event.game_type in SIGNUP_HANDLERS
    else:
        stale = game_type != event.game_type
    if stale:
        log.warning(
            "modal_game_type_mismatch",
            system="discord",
            subsystem="interaction",
            handler="signup_modal_submit",
            event_id=event_id,
            modal_game_type=game_type,
            event_game_type=event.game_type,
        )
        return {"action": "error", "message": STALE_MODAL_MESSAGE}

    fid = values.get("friend_id")
    check = discord_friend_id_check(
        fid,
        user,
        event,
        handler="signup_modal_submit",
        gated=not (fid or "").strip(),
    )
    if isinstance(check, dict):
        return check

    handler = get_signup_handler(event.game_type)
    return handler.apply_modal_submit(event, org_user, user, values)


def handle_rank_status_select(
    event_id: int,
    discord_user_id: str,
    rank_status: str,
) -> dict[str, Any] | None:
    """Save the rank status from the select menu to the Dota profile."""
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="rank_status_select",
    )
    event = _load_event(event_id)
    if event is None:
        return
    handler = _dota_handler(event, event_id, "rank_status_select")
    if handler is None:
        return None
    if _early_refusal(event, discord_user_id, intent=Commitment.MAIN) is not None:
        return None
    return handler.rank_status_select(event, discord_user_id, rank_status)


def handle_rank_medal_select(
    event_id: int,
    discord_user_id: str,
    medal: str,
) -> dict[str, Any]:
    """Handle active rank medal selection. Saves medal and signs up."""
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="rank_medal_select",
    )
    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Not found."}
    handler = _dota_handler(event, event_id, "rank_medal_select")
    if handler is None:
        return {"action": "error", "message": "Not applicable."}
    refusal = _early_refusal(event, discord_user_id, intent=Commitment.MAIN)
    if refusal is not None:
        return refusal
    return handler.rank_medal_select(event, discord_user_id, medal)


def handle_battle_cup_submit(
    event_id: int,
    discord_user_id: str,
    tier: str,
) -> dict[str, Any]:
    """Handle battle cup modal submission. Saves tier and signs up."""
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="battle_cup_submit",
    )
    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Not found."}
    handler = _dota_handler(event, event_id, "battle_cup_submit")
    if handler is None:
        return {"action": "error", "message": "Not applicable."}
    refusal = _early_refusal(event, discord_user_id, intent=Commitment.MAIN)
    if refusal is not None:
        return refusal
    return handler.battle_cup_submit(event, discord_user_id, tier)


def handle_screenshot_upload(
    event_id: int,
    discord_user_id: str,
    screenshot_type: str,
    attachment_url: str,
) -> dict[str, Any]:
    """Validate and save screenshot URL to PlayerDotaProfile."""
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="screenshot_upload",
    )
    event = _load_event(event_id)
    if event is None:
        return {"success": False, "message": "Event not found."}
    handler = _dota_handler(event, event_id, "screenshot_upload")
    if handler is None:
        return {"success": False, "message": "Not applicable."}
    refusal = _early_refusal(event, discord_user_id, intent=Commitment.MAIN)
    if refusal is not None:
        return {"success": False, **refusal}
    result = handler.screenshot_upload(
        event, discord_user_id, screenshot_type, attachment_url
    )
    if result.get("success"):
        result.setdefault("event_id", event.pk)
        result.setdefault("event", event_presentation(event).model_dump(mode="json"))
    return result


def handle_notify_button(event_id: int, discord_user_id: str) -> dict[str, Any]:
    """Handle Notify Me button click. Toggles RepeaterSubscription.

    Game-agnostic. CACHE GUARDRAIL (#268): the subscriber-count cache on the
    EventRepeater (a CACHEOPS model) is invalidated directly — the toggle is
    outside transaction.atomic.
    """
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="notify_button",
    )

    event = _load_event(event_id, select_related=("event_repeater",))
    if event is None:
        return {"subscribed": False}

    if not event.event_repeater:
        return {"subscribed": False}

    try:
        user = CustomUser.objects.get(discordId=str(discord_user_id))
    except CustomUser.DoesNotExist:
        return {"subscribed": False}

    sub, created = RepeaterSubscription.objects.get_or_create(
        event_repeater=event.event_repeater,
        user=user,
    )
    if not created:
        sub.delete()
    invalidate_obj(event.event_repeater)  # Invalidate subscriber count cache
    return {"subscribed": created}


def handle_decline_button(
    event_id: int, discord_user_id: str, discord_username: str | None = None
) -> dict[str, Any]:
    """Handle Decline button click. Records a decline even with no prior signup.

    Game-agnostic.
    """
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="decline_button",
    )
    # local: cycle: events.signups.lifecycle -> events.discord -> handlers
    from events.signups.lifecycle import decline_signup

    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Event not found."}

    if requires_membership(event):
        # Joining the organization on decline would make the decliner a member.
        user = _discord_user(discord_user_id, discord_username, create=False)
        if user is None:
            return {
                "action": "already_declined",
                "message": "You aren't signed up for this event.",
            }
    else:
        org_user, user = _get_org_user(
            event, discord_user_id, discord_username=discord_username
        )
        if org_user is not None:
            bind_contextvars(org_user_id=org_user.pk)
        if user is None:
            return {"action": "error", "message": "Could not create your account."}
    bind_contextvars(user_id=user.pk)

    try:
        decline_signup(event, user, actor=SignupActor.discord(user))
    except ValueError:
        return {"action": "already_declined", "message": "You've already declined."}

    _log_signup(event_id, "declined", discord_user_id, discord_username)
    # notify_signup_changed is dispatched by decline_signup's on_commit hook
    # — do NOT call directly.
    return {
        "action": "declined",
        "message": "You've declined the event.",
        "event_id": event.pk,
        "event": event_presentation(event).model_dump(mode="json"),
    }


def handle_tentative_button(
    event_id: int,
    discord_user_id: str,
    discord_username: str | None = None,
    *,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any]:
    """Handle Tentative button click. Routes through create_tentative_signup.

    Game-agnostic.
    """
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="tentative_button",
    )
    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Event not found."}

    refusal = _early_refusal(
        event,
        discord_user_id,
        intent=Commitment.MAYBE,
        member_role_ids=member_role_ids,
        guild_id=guild_id,
    )
    if refusal is not None:
        return refusal

    org_user, user = _get_org_user(
        event, discord_user_id, discord_username=discord_username, create=True
    )
    if org_user is not None:
        bind_contextvars(org_user_id=org_user.pk)
    if user is not None:
        bind_contextvars(user_id=user.pk)
    if not user:
        return {"action": "error", "message": "Could not create your account."}

    # local: cycle: events.signups.lifecycle -> events.discord -> handlers
    from events.signups.admission import SignupRefused
    from events.signups.lifecycle import create_tentative_signup

    check = discord_friend_id_check(
        None, user, event, handler="tentative_button", intent=Commitment.MAYBE
    )
    if isinstance(check, dict):
        return check

    try:
        signup = create_tentative_signup(event, user, actor=SignupActor.discord(user))
    except SignupRefused as exc:
        refused = refusal_response(event, exc)
        if exc.result.codes == ["already_signed_up"]:
            refused["action"] = "already_tentative"
        return refused
    except ValueError as e:
        log.warning(
            "signup_rejected", system="discord", subsystem="interaction", reason=str(e)
        )
        return {"action": "error", "message": str(e)}

    _log_signup(event_id, "tentative", discord_user_id, discord_username)
    log.info(
        "tentative_created",
        system="discord",
        subsystem="interaction",
        user_id=user.pk,
        event_id=event.pk,
        signup_id=signup.pk,
    )
    # notify_signup_changed is dispatched by create_tentative_signup's on_commit
    # hook — do NOT call directly.
    result: dict[str, Any] = {
        "action": "tentative",
        "message": "Marked as tentative.",
        "event_id": event.pk,
        "event": event_presentation(event).model_dump(mode="json"),
    }
    notice = friend_id_notice(event, user)
    if notice is not None:
        result["notice"] = notice
    return result


def handle_set_position(
    event_id: int,
    discord_user_id: str,
    position: int,
) -> dict[str, str]:
    """Set a single position flag (pos_N=True) on the user's PlayerDotaProfile."""
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="set_position",
    )
    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Event not found."}
    handler = _dota_handler(event, event_id, "set_position")
    if handler is None:
        return {"action": "error", "message": "Not applicable."}
    return handler.set_position(event, discord_user_id, position)


def handle_get_rank_flow_state(
    event_id: int,
    discord_user_id: str,
) -> dict[str, object]:
    """Read the state the pos_confirm flow needs to render the next view."""
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="get_rank_flow_state",
    )
    event = _load_event(event_id)
    if event is None:
        return {"error": "event_not_found", "message": "Event not found."}
    handler = _dota_handler(event, event_id, "get_rank_flow_state")
    if handler is None:
        return {"error": "not_applicable", "message": "Not applicable."}
    return handler.get_rank_flow_state(event, discord_user_id)


def handle_save_positions(
    event_id: int,
    discord_user_id: str,
    positions: list[int],
) -> dict[str, str]:
    """Save positions for the user's signup on this event."""
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="save_positions",
    )
    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Event not found."}
    handler = _dota_handler(event, event_id, "save_positions")
    if handler is None:
        return {"action": "error", "message": "Not applicable."}
    return handler.save_positions(event, discord_user_id, positions)


def _on_behalf_refused(
    event: Any, result: EligibilityResult, target_name: str | None
) -> dict[str, Any]:
    payload = refusal_payload(event, result, result.reasons[0].message)
    payload["target_name"] = target_name
    return payload


def handle_on_behalf_signup(
    event_id: int,
    actor_discord_id: str,
    target_discord_id: str,
    target_role_ids: list[str] | None = None,
    *,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any]:
    """A member signs up another member from the signup post's member picker.

    ``member_role_ids`` are the actor's roles and ``target_role_ids`` the
    target's, both read by the bot from the interaction. Neither account is
    created here.
    """
    log.info(
        "handler_invoked",
        system="discord",
        subsystem="interaction",
        handler="on_behalf_signup",
    )
    # local: cycle: events.signups.lifecycle/on_behalf -> events.discord -> handlers
    from events.signups.admission import SignupRefused
    from events.signups.lifecycle import process_rsvp
    from events.signups.on_behalf import actor_reasons, unknown_target_reason

    event = _load_event(event_id)
    if event is None:
        return {"action": "error", "message": "Event not found."}
    if str(actor_discord_id) == str(target_discord_id):
        return {
            "action": "error",
            "message": "Use the Sign Up button to sign yourself up.",
        }
    actor = _discord_user(actor_discord_id, None, create=False)
    actor_facts = (
        membership_facts(event, actor, role_ids=member_role_ids, guild_id=guild_id)
        if actor is not None and requires_membership(event)
        else None
    )
    if actor is not None:
        bind_contextvars(user_id=actor.pk)
    refused = actor_reasons(event, actor, actor_facts)
    if refused or actor is None:
        return _on_behalf_refused(event, EligibilityResult(tuple(refused)), None)
    target = _discord_user(target_discord_id, None, create=False)
    if target is None:
        return _on_behalf_refused(
            event, EligibilityResult((unknown_target_reason(),)), None
        )
    target_name = org_display_name(target, event.organization_id)
    target_facts = (
        membership_facts(event, target, role_ids=target_role_ids, guild_id=guild_id)
        if requires_membership(event)
        else None
    )
    try:
        signup = process_rsvp(
            event,
            target,
            actor=SignupActor.discord(actor),
            membership=target_facts,
            actor_membership=actor_facts,
        )
    except SignupRefused as exc:
        return _on_behalf_refused(event, exc.result, target_name)
    except ValueError as exc:
        return {"action": "error", "message": str(exc)}
    _log_signup(event_id, "signup_on_behalf", target_discord_id)
    log.info(
        "signup_on_behalf_created",
        system="discord",
        subsystem="interaction",
        event_id=event.pk,
        actor_id=actor.pk,
        target_user_id=target.pk,
        signup_id=signup.pk,
        signup_status=signup.status,
    )
    return {
        "action": "signed_up",
        "status": signup.status,
        "event_id": event.pk,
        "event": event_presentation(event).model_dump(mode="json"),
        "target_name": target_name,
    }
