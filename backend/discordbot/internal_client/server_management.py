"""HTTP wrappers for the server-management sync pipeline.

Same contract as ``voice_actions.py``: synchronous, pydantic-validated, and
a typed fallback instead of an exception. Plan fallbacks are always
``available=False``, never empty desired sets.
"""

from typing import Any

import requests
from pydantic import BaseModel, ValidationError

from app.internal_client import transport
from discordbot.server_management.internal_schemas import (
    ChannelPlan,
    DueCleanup,
    GenerationResponse,
    JobUpdate,
    LeaseResponse,
    OccupancyEntry,
    OccupancyReport,
    OccupancyReportResponse,
    OccupancyResponse,
    OrgList,
    RecordUpdate,
    RecordUpdateResponse,
    RecordUpdates,
    RevocationPlan,
    RevocationResult,
    SyncPlan,
    SyncResult,
    SyncResultResponse,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

_BASE = "/discord/server-management"


def _json(resp: requests.Response | None, *, accept: tuple[int, ...] = ()) -> Any:
    if resp is None or not (resp.ok or resp.status_code in accept):
        return None
    try:
        return resp.json()
    except ValueError:
        return None


def _parse[M: BaseModel](model: type[M], payload: Any) -> M | None:
    if payload is None:
        return None
    try:
        return model.model_validate(payload)
    except ValidationError:
        log.warning(
            "dsm_internal_response_invalid",
            system="discord",
            subsystem="server_management",
            model=model.__name__,
        )
        return None


def fetch_org_ids() -> OrgList | None:
    return _parse(OrgList, _json(transport.get(f"{_BASE}/orgs/")))


def acquire_lease(org_id: int) -> LeaseResponse | None:
    resp = transport.post(f"{_BASE}/orgs/{org_id}/lease/", {})
    return _parse(LeaseResponse, _json(resp, accept=(409,)))


def release_lease(org_id: int, lease_id: str) -> None:
    transport.delete(f"{_BASE}/orgs/{org_id}/lease/{lease_id}/")


def fetch_generation(org_id: int) -> int | None:
    parsed = _parse(
        GenerationResponse, _json(transport.get(f"{_BASE}/orgs/{org_id}/generation/"))
    )
    return parsed.generation if parsed else None


def fetch_sync_plan(org_id: int) -> SyncPlan:
    parsed = _parse(SyncPlan, _json(transport.get(f"{_BASE}/orgs/{org_id}/plan/")))
    return parsed or SyncPlan(available=False)


def post_sync_result(org_id: int, result: SyncResult) -> SyncResultResponse | None:
    resp = transport.post(
        f"{_BASE}/orgs/{org_id}/sync-result/", result.model_dump(mode="json")
    )
    return _parse(SyncResultResponse, _json(resp))


def clear_pending(org_id: int) -> None:
    transport.delete(f"{_BASE}/orgs/{org_id}/pending/")


def fetch_revocation_plan(rev_id: int) -> RevocationPlan:
    parsed = _parse(
        RevocationPlan, _json(transport.get(f"{_BASE}/revocations/{rev_id}/"))
    )
    return parsed or RevocationPlan(available=False)


def acquire_revocation_lease(rev_id: int) -> LeaseResponse | None:
    resp = transport.post(f"{_BASE}/revocations/{rev_id}/lease/", {})
    return _parse(LeaseResponse, _json(resp, accept=(409,)))


def release_revocation_lease(rev_id: int, lease_id: str) -> None:
    transport.delete(f"{_BASE}/revocations/{rev_id}/lease/{lease_id}/")


def post_revocation_result(rev_id: int, result: RevocationResult) -> bool:
    resp = transport.post(
        f"{_BASE}/revocations/{rev_id}/result/", result.model_dump(mode="json")
    )
    return resp is not None and resp.ok


def fetch_channel_plan(
    scope_kind: str, scope_id: int, category_id: str | None = None
) -> ChannelPlan:
    params: dict[str, str | int] = {"scope": scope_kind, "id": scope_id}
    if category_id:
        params["category_id"] = category_id
    parsed = _parse(
        ChannelPlan, _json(transport.get(f"{_BASE}/channels/plan/", params=params))
    )
    return parsed or ChannelPlan(available=False)


def post_record_updates(updates: list[RecordUpdate]) -> RecordUpdateResponse | None:
    resp = transport.post(
        f"{_BASE}/channels/record/",
        RecordUpdates(updates=updates).model_dump(mode="json"),
    )
    return _parse(RecordUpdateResponse, _json(resp))


def fetch_due_cleanup() -> DueCleanup | None:
    return _parse(DueCleanup, _json(transport.get(f"{_BASE}/channels/due-cleanup/")))


def release_cleanup(lease_id: str) -> None:
    transport.delete(f"{_BASE}/channels/due-cleanup/{lease_id}/")


def fetch_occupancy(channel_ids: list[str]) -> dict[str, OccupancyEntry | None] | None:
    parsed = _parse(
        OccupancyResponse,
        _json(
            transport.get(
                f"{_BASE}/occupancy/", params={"channel_ids": ",".join(channel_ids)}
            )
        ),
    )
    return parsed.channels if parsed else None


def post_occupancy(report: OccupancyReport) -> bool:
    resp = transport.post(f"{_BASE}/occupancy/", report.model_dump(mode="json"))
    return _parse(OccupancyReportResponse, _json(resp)) is not None


def post_job(job_id: str, update: JobUpdate) -> bool:
    resp = transport.post(f"{_BASE}/jobs/{job_id}/", update.model_dump(mode="json"))
    return resp is not None and resp.ok
