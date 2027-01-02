"""HTTP client for ``seasons/views/internal.py``. No database access."""

from pydantic import BaseModel, ValidationError

from common.internal_client import transport
from seasons.notices.schemas import ChannelStartBody, FinishBody, PlanOut, SweepOut
from telemetry.logging import get_logger

log = get_logger(__name__)


def _post[Result: BaseModel](path: str, schema: type[Result]) -> Result | None:
    response = transport.post(path, {})
    if response is None or response.status_code != 200:
        return None
    try:
        return schema.model_validate(response.json())
    except (ValueError, ValidationError):
        log.error(
            "season_notice_bad_response",
            system="seasons",
            subsystem="internal_client",
            http_path=path,
        )
        return None


def sweep_notices() -> list[int]:
    result = _post("/seasons/notices/sweep/", SweepOut)
    return [] if result is None else result.notice_ids


def plan_notice(notice_id: int) -> PlanOut | None:
    """None when the notice is gone or the backend cannot be reached."""
    return _post(f"/seasons/notices/{notice_id}/plan/", PlanOut)


def start_channel(notice_id: int, token: str) -> bool:
    """Whether this attempt may post; False also when the answer was lost."""
    response = transport.post(
        f"/seasons/notices/{notice_id}/channel-start/",
        ChannelStartBody(attempt_token=token).model_dump(mode="json"),
    )
    return response is not None and response.status_code == 200


def finish_notice(notice_id: int, body: FinishBody) -> bool:
    response = transport.post(
        f"/seasons/notices/{notice_id}/finish/", body.model_dump(mode="json")
    )
    return response is not None and response.status_code == 200
