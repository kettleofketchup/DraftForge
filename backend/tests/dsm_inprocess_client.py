"""Daphne-side adapter for synchronous TEST-only role syncing."""

from typing import Any

from django.core.cache import cache
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from discordbot.server_management import internal_views, internal_views_channels, plan
from discordbot.server_management.constants import pending_key
from discordbot.server_management.internal_schemas import (
    LeaseResponse,
    OrgList,
    RevocationPlan,
    RevocationResult,
    SyncPlan,
    SyncResult,
    SyncResultResponse,
)
from discordbot.server_management.internal_schemas_channels import (
    ChannelPlan,
    DueCleanup,
    JobUpdate,
    OccupancyEntry,
    OccupancyResponse,
    RecordUpdate,
    RecordUpdateResponse,
    RecordUpdates,
    WriteFenceRequest,
    WriteFenceResponse,
)


def _call(
    view: Any, method: str, body: dict[str, Any] | None = None, **kwargs: Any
) -> Response:
    raw = getattr(APIRequestFactory(), method)("/", body or {}, format="json")
    return getattr(view.cls(), method)(Request(raw, parsers=[JSONParser()]), **kwargs)


def _post(view: Any, body: dict[str, Any], **kwargs: Any) -> Response:
    return _call(view, "post", body, **kwargs)


class InProcessClient:
    def fetch_org_ids(self) -> OrgList:
        return plan.syncable_org_list()

    def acquire_lease(self, org_id: int) -> LeaseResponse | None:
        response = _post(internal_views.acquire_lease, {}, org_id=org_id)
        return (
            LeaseResponse.model_validate(response.data)
            if response.status_code in (200, 409)
            else None
        )

    def release_lease(self, org_id: int, lease_id: str) -> None:
        _call(internal_views.release_lease, "delete", org_id=org_id, lease_id=lease_id)

    def fetch_generation(self, org_id: int) -> int | None:
        row = plan.management_for(org_id)
        return row.sync_generation if row else None

    def fetch_sync_plan(self, org_id: int) -> SyncPlan:
        return plan.build_sync_plan(org_id)

    def post_sync_result(
        self, org_id: int, result: SyncResult
    ) -> SyncResultResponse | None:
        response = _post(
            internal_views.sync_result, result.model_dump(mode="json"), org_id=org_id
        )
        return (
            SyncResultResponse.model_validate(response.data)
            if response.status_code == 200
            else None
        )

    def clear_pending(self, org_id: int) -> None:
        cache.delete(pending_key(org_id))

    def fetch_revocation_plan(self, rev_id: int) -> RevocationPlan:
        return plan.build_revocation_plan(rev_id)

    def acquire_revocation_lease(self, rev_id: int) -> LeaseResponse | None:
        response = _post(
            internal_views.acquire_revocation_lease, {}, revocation_id=rev_id
        )
        return (
            LeaseResponse.model_validate(response.data)
            if response.status_code in (200, 409)
            else None
        )

    def release_revocation_lease(self, rev_id: int, lease_id: str) -> None:
        _call(
            internal_views.release_revocation_lease,
            "delete",
            revocation_id=rev_id,
            lease_id=lease_id,
        )

    def post_revocation_result(self, rev_id: int, result: RevocationResult) -> bool:
        return (
            _post(
                internal_views.revocation_result,
                result.model_dump(mode="json"),
                revocation_id=rev_id,
            ).status_code
            == 200
        )

    def acquire_scope_lease(self, kind: str, pk: int) -> LeaseResponse | None:
        response = _post(internal_views_channels.scope_lease, {}, kind=kind, pk=pk)
        return (
            LeaseResponse.model_validate(response.data)
            if response.status_code in (200, 409) and "acquired" in response.data
            else None
        )

    def release_scope_lease(self, kind: str, pk: int, lease_id: str) -> None:
        _call(
            internal_views_channels.scope_lease,
            "delete",
            kind=kind,
            pk=pk,
            lease_id=lease_id,
        )

    def fetch_channel_plan(
        self,
        scope_kind: str,
        scope_id: int,
        category_id: str | None = None,
        *,
        job_id: str | None = None,
    ) -> ChannelPlan:
        params: dict[str, Any] = {"scope": scope_kind, "id": scope_id}
        if category_id:
            params["category_id"] = category_id
        if job_id:
            params["job_id"] = job_id
        response = _call(internal_views_channels.channel_plan, "get", params)
        return ChannelPlan.model_validate(response.data)

    def post_record_updates(self, updates: list[RecordUpdate]) -> RecordUpdateResponse:
        response = _post(
            internal_views_channels.channel_record,
            RecordUpdates(updates=updates).model_dump(mode="json"),
        )
        return RecordUpdateResponse.model_validate(response.data)

    def fetch_due_cleanup(self) -> DueCleanup:
        response = _call(internal_views_channels.due_cleanup, "get")
        return DueCleanup.model_validate(response.data)

    def release_cleanup(self, lease_id: str) -> None:
        _call(internal_views_channels.release_cleanup, "delete", lease_id=lease_id)

    def fetch_occupancy(
        self, channel_ids: list[str]
    ) -> dict[str, OccupancyEntry | None]:
        response = _call(
            internal_views_channels.occupancy,
            "get",
            {"channel_ids": ",".join(channel_ids)},
        )
        return OccupancyResponse.model_validate(response.data).channels

    def post_job(self, job_id: str, update: JobUpdate) -> bool:
        return (
            _post(
                internal_views_channels.job_update,
                update.model_dump(mode="json"),
                job_id=job_id,
            ).status_code
            == 204
        )

    def check_write_fence(self, request: WriteFenceRequest) -> bool:
        response = _post(
            internal_views_channels.write_fence, request.model_dump(mode="json")
        )
        return WriteFenceResponse.model_validate(response.data).allowed
