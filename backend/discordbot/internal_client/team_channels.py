from common.internal_client import transport
from discordbot.internal_client.server_management import _BASE, _json, _parse
from discordbot.server_management.internal_schemas import LeaseResponse
from discordbot.server_management.internal_schemas_channels import (
    ChannelPlan,
    DueCleanup,
    JobUpdate,
    OccupancyEntry,
    OccupancyReport,
    OccupancyReportResponse,
    OccupancyResponse,
    RecordUpdate,
    RecordUpdateResponse,
    RecordUpdates,
    WriteFenceRequest,
    WriteFenceResponse,
)


def fetch_channel_plan(
    scope_kind: str,
    scope_id: int,
    category_id: str | None = None,
    *,
    job_id: str | None = None,
) -> ChannelPlan:
    params: dict[str, str | int] = {"scope": scope_kind, "id": scope_id}
    if category_id:
        params["category_id"] = category_id
    if job_id:
        params["job_id"] = job_id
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


def acquire_scope_lease(kind: str, pk: int) -> LeaseResponse | None:
    return _parse(
        LeaseResponse,
        _json(
            transport.post(f"{_BASE}/channels/{kind}/{pk}/lease/", {}), accept=(409,)
        ),
    )


def release_scope_lease(kind: str, pk: int, lease_id: str) -> None:
    transport.delete(f"{_BASE}/channels/{kind}/{pk}/lease/{lease_id}/")


def check_write_fence(request: WriteFenceRequest) -> bool:
    parsed = _parse(
        WriteFenceResponse,
        _json(
            transport.post(
                f"{_BASE}/channels/write-fence/", request.model_dump(mode="json")
            )
        ),
    )
    return bool(parsed and parsed.allowed)
