"""HTTP clients for ``notifications/internal_views.py``. No database access.

Both return None when the backend cannot be reached or answers badly, after
retrying None/5xx answers. A plan is only retried when it carries a dedupe
scope: a retried plan then sees its first attempt's rows as duplicates.
"""

import time
from collections.abc import Callable, Sequence

import requests
from pydantic import ValidationError

from common.internal_client import transport
from notifications.registry import Channel
from notifications.schemas import (
    PlanBody,
    PlanResponse,
    RecipientRef,
    RecordBody,
    RecordResponse,
    ResultBody,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

_LOG = {"system": "notifications", "subsystem": "internal_client"}
_RETRY_DELAYS: tuple[float, ...] = (0.5, 2.0)
PLAN_PATH = "/notifications/plan/"
DELIVERIES_PATH = "/notifications/deliveries/"


def _retryable(resp: requests.Response | None) -> bool:
    return resp is None or resp.status_code >= 500


def _call(
    send: Callable[[], requests.Response | None], *, retry: bool
) -> requests.Response | None:
    resp = send()
    for delay in _RETRY_DELAYS if retry else ():
        if not _retryable(resp):
            break
        time.sleep(delay)
        resp = send()
    return None if _retryable(resp) else resp


def plan_deliveries_remote(
    message_key: str,
    recipients: Sequence[RecipientRef],
    *,
    organization_id: int | None,
    event_id: int | None = None,
    tournament_id: int | None = None,
    dedupe_scope: str | None = None,
    channel: Channel = Channel.DM,
) -> PlanResponse | None:
    """One plan item per recipient, in order; None when planning failed."""
    payload = PlanBody(
        message_key=message_key,
        recipients=list(recipients),
        organization_id=organization_id,
        event_id=event_id,
        tournament_id=tournament_id,
        dedupe_scope=dedupe_scope,
        channel=channel,
    ).model_dump(mode="json")
    resp = _call(
        lambda: transport.post(PLAN_PATH, payload), retry=dedupe_scope is not None
    )
    if resp is None or resp.status_code != 200:
        log.error(
            "notification_plan_unavailable",
            **_LOG,
            message_key=message_key,
            recipients=len(recipients),
            http_status_code=None if resp is None else resp.status_code,
        )
        return None
    try:
        plan = PlanResponse.model_validate(resp.json())
    except (ValueError, ValidationError):
        plan = None
    if plan is None or [i.index for i in plan.items] != list(range(len(recipients))):
        log.error("notification_plan_bad_response", **_LOG, message_key=message_key)
        return None
    return plan


def record_results_remote(results: Sequence[ResultBody]) -> RecordResponse | None:
    if not results:
        return RecordResponse(updated=0, ignored=0)
    payload = RecordBody(results=list(results)).model_dump(mode="json")
    resp = _call(lambda: transport.patch(DELIVERIES_PATH, payload), retry=True)
    if resp is None or resp.status_code != 200:
        log.error(
            "delivery_record_unavailable",
            **_LOG,
            results=len(results),
            http_status_code=None if resp is None else resp.status_code,
        )
        return None
    try:
        return RecordResponse.model_validate(resp.json())
    except (ValueError, ValidationError):
        log.error("delivery_record_bad_response", **_LOG, results=len(results))
        return None
