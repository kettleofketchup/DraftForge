from typing import Any, Protocol

from discordbot.server_management.discord_api import Result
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


class ServerManagementClient(Protocol):
    def fetch_org_ids(self) -> OrgList | None: ...

    def acquire_lease(self, org_id: int) -> LeaseResponse | None: ...

    def release_lease(self, org_id: int, lease_id: str) -> None: ...

    def fetch_generation(self, org_id: int) -> int | None: ...

    def fetch_sync_plan(self, org_id: int) -> SyncPlan: ...

    def post_sync_result(
        self, org_id: int, result: SyncResult
    ) -> SyncResultResponse | None: ...

    def clear_pending(self, org_id: int) -> None: ...

    def fetch_revocation_plan(self, rev_id: int) -> RevocationPlan: ...

    def acquire_revocation_lease(self, rev_id: int) -> LeaseResponse | None: ...

    def release_revocation_lease(self, rev_id: int, lease_id: str) -> None: ...

    def post_revocation_result(self, rev_id: int, result: RevocationResult) -> bool: ...

    def fetch_channel_plan(
        self, scope_kind: str, scope_id: int, category_id: str | None = None
    ) -> ChannelPlan: ...

    def post_record_updates(
        self, updates: list[RecordUpdate]
    ) -> RecordUpdateResponse | None: ...

    def fetch_due_cleanup(self) -> DueCleanup | None: ...

    def release_cleanup(self, lease_id: str) -> None: ...

    def fetch_occupancy(
        self, channel_ids: list[str]
    ) -> dict[str, OccupancyEntry | None] | None: ...

    def post_job(self, job_id: str, update: JobUpdate) -> bool: ...


class DiscordApi(Protocol):
    def get_guild(self, g: str) -> Result[dict[str, Any]]: ...

    def get_bot_user(self, g: str) -> Result[dict[str, Any]]: ...

    def get_member(self, g: str, u: str) -> Result[dict[str, Any]]: ...

    def list_channels(self, g: str) -> Result[list[dict[str, Any]]]: ...

    def list_members(self, g: str) -> Result[list[dict[str, Any]]]: ...

    def edit_role(
        self,
        g: str,
        r: str,
        *,
        name: str | None = None,
        permissions: str | None = None,
        reason: str,
    ) -> Result[dict[str, Any]]: ...

    def delete_role(self, g: str, r: str, reason: str) -> Result[None]: ...

    def add_member_role(self, g: str, u: str, r: str, reason: str) -> Result[None]: ...

    def remove_member_role(
        self, g: str, u: str, r: str, reason: str
    ) -> Result[None]: ...

    def put_role_overwrite(
        self, c: str, role_id: str, allow: int, deny: int = 0, *, reason: str
    ) -> Result[None]: ...

    def delete_role_overwrite(
        self, c: str, role_id: str, reason: str
    ) -> Result[None]: ...

    def create_channel(
        self,
        g: str,
        *,
        name: str,
        type: int,
        parent_id: str,
        user_limit: int,
        reason: str,
    ) -> Result[dict[str, Any]]: ...

    def get_channel(self, c: str) -> Result[dict[str, Any]]: ...

    def delete_channel(self, c: str, reason: str) -> Result[None]: ...

    def get_voice_state(self, g: str, u: str) -> Result[dict[str, Any]]: ...

    def clear_server_mute(self, g: str, u: str, reason: str) -> Result[None]: ...

    def move_member(
        self, g: str, u: str, channel_id: str | None, reason: str
    ) -> Result[None]: ...
