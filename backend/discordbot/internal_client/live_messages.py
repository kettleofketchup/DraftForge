"""Worker client for the live Discord edit queue: claim, acknowledge and expire."""

from common.internal_client import transport
from common.internal_client.transport import InternalAPIUnavailable
from discordbot.schemas import (
    LIVE_EDIT_SCAN_HEADER,
    LiveEditClaim,
    LiveEditFinish,
    LiveEditScan,
)


def claim_edit(
    *, discord_user_id: str | None = None
) -> LiveEditClaim | LiveEditScan | None:
    body = {"discord_user_id": discord_user_id} if discord_user_id is not None else {}
    response = transport.post("/discord/live-messages/claim/", body)
    if response is None or response.status_code not in (200, 204):
        raise InternalAPIUnavailable("live edit claim failed")
    if response.status_code == 204:
        if response.headers.get(LIVE_EDIT_SCAN_HEADER) == LiveEditScan.LIMIT_REACHED:
            return LiveEditScan.LIMIT_REACHED
        return None
    try:
        return LiveEditClaim.model_validate(response.json())
    except ValueError as exc:
        raise InternalAPIUnavailable("invalid live edit claim") from exc


def finish_edit(pk: int, result: LiveEditFinish) -> bool:
    response = transport.post(
        f"/discord/live-messages/{pk}/finish/", result.model_dump(mode="json")
    )
    if response is None or response.status_code not in (204, 409):
        raise InternalAPIUnavailable("live edit acknowledgement failed")
    return response.status_code == 204


def expire_edits() -> int:
    response = transport.post("/discord/live-messages/expire/", {})
    if response is None or response.status_code != 200:
        raise InternalAPIUnavailable("live message expiry failed")
    try:
        expired = response.json()["expired"]
    except (ValueError, KeyError, TypeError) as exc:
        raise InternalAPIUnavailable("invalid live message expiry response") from exc
    if type(expired) is not int:
        raise InternalAPIUnavailable("invalid live message expiry response")
    return expired
