"""Daphne-side adapter for synchronous TEST-only job draining."""

from typing import Any

from django.core.cache import cache
from django.utils import timezone
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from discordbot.server_management import channels_service, internal_views, jobs, plan
from discordbot.server_management.constants import pending_key
from discordbot.server_management.internal_schemas import (
    ChannelPlan,
    DueCleanup,
    JobUpdate,
    LeaseResponse,
    OccupancyEntry,
    OrgList,
    RecordUpdate,
    RecordUpdateResponse,
    RevocationPlan,
    RevocationResult,
    SyncPlan,
    SyncResult,
    SyncResultResponse,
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

    def fetch_channel_plan(
        self, scope_kind: str, scope_id: int, category_id: str | None = None
    ) -> ChannelPlan:
        return channels_service.channel_plan((scope_kind, scope_id), category_id)

    def post_record_updates(self, updates: list[RecordUpdate]) -> RecordUpdateResponse:
        return channels_service.record_update(updates)

    def fetch_due_cleanup(self) -> DueCleanup:
        return channels_service.due_cleanup(timezone.now())

    def release_cleanup(self, lease_id: str) -> None:
        channels_service.release_cleanup(lease_id)

    def fetch_occupancy(
        self, channel_ids: list[str]
    ) -> dict[str, OccupancyEntry | None]:
        return channels_service.read_occupancy(channel_ids)

    def post_job(self, job_id: str, update: JobUpdate) -> bool:
        return jobs.update_job(job_id, update)
