"""HTTP wrappers for the server-management sync pipeline.

Same contract as ``voice_actions.py``: synchronous, pydantic-validated, and
a typed fallback instead of an exception. Plan fallbacks are always
``available=False``, never empty desired sets.
"""

from typing import Any

import requests
from pydantic import BaseModel, ValidationError

from common.internal_client import transport
from discordbot.server_management.internal_schemas import (
    GenerationResponse,
    LeaseResponse,
    OrgList,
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
