"""Discord bot's HTTP wrapper around the internal signup API.

The bot process must not touch the ORM (overlay-fs / page-cache divergence
between the bot and Daphne containers means writes from the bot are invisible
to the backend). Every callback that used to call ``events.discord.handle_*``
in-process now POSTs here so the backend is the sole writer.

The lower-level transport helpers (``post``, ``X-Internal-Token`` auth,
URL/timeout config) live in ``common.internal_client.transport`` — this module just
contains the bot-side wrappers for the signup-flow endpoints.

Each function mirrors the handler's keyword signature and returns the
handler's dict (or an empty dict where the handler returns None / on network
failure). Callers must remain dict-result tolerant.

Responses are validated with ``SignupActionResponse`` — a single pydantic
envelope that covers every action variant — and re-emitted as a plain dict so
existing consumers (which key off ``result["action"]``, ``result.get("subscribed")``,
etc.) are unaffected.
"""

from __future__ import annotations

from typing import Any

from common.internal_client import transport
from events.schemas import RankFlowStateResponse, SignupActionResponse


def _validated(resp: Any, default: dict[str, Any]) -> dict[str, Any]:
    """Coerce an internal-API response through ``SignupActionResponse``.

    Returns ``default`` (a dict) when the HTTP layer failed or the body isn't
    JSON. On success the validated payload is serialised back to a plain dict
    so callers see no behavioural change.
    """
    if resp is None or not resp.ok:
        return default
    try:
        payload = resp.json()
    except ValueError:
        return default
    return SignupActionResponse.model_validate(payload).model_dump()


def _hint(member_role_ids: list[str] | None, guild_id: str | None) -> dict[str, Any]:
    if member_role_ids is None or guild_id is None:
        return {}
    return {"member_role_ids": member_role_ids, "guild_id": guild_id}


def signup_button(
    *,
    event_id: int,
    discord_user_id: str,
    discord_username: str | None = None,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
    deferred: bool = False,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"event_id": event_id, "discord_user_id": discord_user_id}
    if discord_username is not None:
        payload["discord_username"] = discord_username
    payload.update(_hint(member_role_ids, guild_id))
    if deferred:
        payload["deferred"] = True
    return _validated(
        transport.post("/discord/signup-button/", payload),
        default={"action": "error", "message": "Signup service unavailable."},
    )


def signup_modal_submit(
    *,
    event_id: int,
    discord_user_id: str,
    game_type: int | None,
    values: dict[str, Any] | None,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any]:
    return _validated(
        transport.post(
            "/discord/signup-modal-submit/",
            {
                "event_id": event_id,
                "discord_user_id": discord_user_id,
                "game_type": game_type,
                "values": values or {},
                **_hint(member_role_ids, guild_id),
            },
        ),
        default={"action": "error", "message": "Signup service unavailable."},
    )


def rank_status_select(
    *,
    event_id: int,
    discord_user_id: str,
    rank_status: str,
) -> None:
    """Original handler returns None — preserve that contract."""
    transport.post(
        "/discord/rank-status-select/",
        {
            "event_id": event_id,
            "discord_user_id": discord_user_id,
            "rank_status": rank_status,
        },
    )
    return None


def rank_medal_select(
    *,
    event_id: int,
    discord_user_id: str,
    medal: str,
) -> dict[str, Any]:
    return _validated(
        transport.post(
            "/discord/rank-medal-select/",
            {
                "event_id": event_id,
                "discord_user_id": discord_user_id,
                "medal": medal,
            },
        ),
        default={"action": "error", "message": "Signup service unavailable."},
    )


def battle_cup_submit(
    *,
    event_id: int,
    discord_user_id: str,
    tier: str,
) -> dict[str, Any]:
    return _validated(
        transport.post(
            "/discord/battle-cup-submit/",
            {
                "event_id": event_id,
                "discord_user_id": discord_user_id,
                "tier": tier,
            },
        ),
        default={"action": "error", "message": "Signup service unavailable."},
    )


def screenshot_upload(
    *,
    event_id: int,
    discord_user_id: str,
    screenshot_type: str,
    attachment_url: str,
) -> dict[str, Any]:
    return _validated(
        transport.post(
            "/discord/screenshot-upload/",
            {
                "event_id": event_id,
                "discord_user_id": discord_user_id,
                "screenshot_type": screenshot_type,
                "attachment_url": attachment_url or "",
            },
        ),
        default={"success": False, "message": "Upload service unavailable."},
    )


def notify_button(
    *,
    event_id: int,
    discord_user_id: str,
) -> dict[str, Any]:
    return _validated(
        transport.post(
            "/discord/notify-button/",
            {"event_id": event_id, "discord_user_id": discord_user_id},
        ),
        default={"subscribed": False},
    )


def decline_button(
    *,
    event_id: int,
    discord_user_id: str,
    discord_username: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"event_id": event_id, "discord_user_id": discord_user_id}
    if discord_username is not None:
        payload["discord_username"] = discord_username
    return _validated(
        transport.post("/discord/decline-button/", payload),
        default={"action": "error", "message": "Decline service unavailable."},
    )


def tentative_button(
    *,
    event_id: int,
    discord_user_id: str,
    discord_username: str | None = None,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"event_id": event_id, "discord_user_id": discord_user_id}
    if discord_username is not None:
        payload["discord_username"] = discord_username
    payload.update(_hint(member_role_ids, guild_id))
    return _validated(
        transport.post("/discord/tentative-button/", payload),
        default={"action": "error", "message": "Tentative service unavailable."},
    )


def on_behalf_signup(
    *,
    event_id: int,
    actor_discord_id: str,
    target_discord_id: str,
    target_role_ids: list[str] | None = None,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "event_id": event_id,
        "actor_discord_id": actor_discord_id,
        "target_discord_id": target_discord_id,
    }
    if target_role_ids is not None:
        payload["target_role_ids"] = target_role_ids
    payload.update(_hint(member_role_ids, guild_id))
    return _validated(
        transport.post("/discord/on-behalf-signup/", payload),
        default={"action": "error", "message": "Signup service unavailable."},
    )


def save_positions(
    *,
    event_id: int,
    discord_user_id: str,
    positions: list[int],
) -> dict[str, Any]:
    """Persist Dota position picks. ``positions``: list[int]."""
    return _validated(
        transport.post(
            "/discord/save-positions/",
            {
                "event_id": event_id,
                "discord_user_id": discord_user_id,
                "positions": list(positions or []),
            },
        ),
        default={"action": "error", "message": "Position service unavailable."},
    )


def set_position(
    *,
    event_id: int,
    discord_user_id: str,
    position: int,
) -> dict[str, Any]:
    """Set a single pos_N=True on the user's Dota profile (legacy per-click flow)."""
    return _validated(
        transport.post(
            "/discord/set-position/",
            {
                "event_id": event_id,
                "discord_user_id": discord_user_id,
                "position": int(position),
            },
        ),
        default={"action": "error", "message": "Position service unavailable."},
    )


def get_rank_flow_state(
    *,
    event_id: int,
    discord_user_id: str,
) -> dict[str, Any]:
    """Fetch rank_status / require_screenshot / min_mmr for the pos_confirm view.

    Validated against ``RankFlowStateResponse`` (separate from
    ``SignupActionResponse`` — this endpoint returns rank state, not an
    action). Returns a plain dict so the bot can branch on ``state["error"]``.
    """
    resp = transport.post(
        "/discord/rank-flow-state/",
        {"event_id": event_id, "discord_user_id": discord_user_id},
    )
    if resp is None or not resp.ok:
        return {
            "error": "internal_api_unreachable",
            "message": "Could not fetch state.",
        }
    try:
        payload = resp.json()
    except ValueError:
        return {
            "error": "internal_api_unreachable",
            "message": "Could not fetch state.",
        }
    return RankFlowStateResponse.model_validate(payload).model_dump()
