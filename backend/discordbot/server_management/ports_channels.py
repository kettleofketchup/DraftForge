from typing import Any, Protocol

from discordbot.server_management.discord_api import Result
from discordbot.server_management.internal_schemas import LeaseResponse
from discordbot.server_management.internal_schemas_channels import (
    ChannelPlan,
    DueCleanup,
    JobUpdate,
    OccupancyEntry,
    RecordUpdate,
    RecordUpdateResponse,
    WriteFenceRequest,
)
from discordbot.server_management.ports import DiscordApi as RoleDiscordApi


class TeamChannelsClient(Protocol):
    def acquire_scope_lease(self, kind: str, pk: int) -> LeaseResponse | None: ...

    def release_scope_lease(self, kind: str, pk: int, lease_id: str) -> None: ...

    def fetch_channel_plan(
        self,
        scope_kind: str,
        scope_id: int,
        category_id: str | None = None,
        *,
        job_id: str | None = None,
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

    def check_write_fence(self, request: WriteFenceRequest) -> bool: ...


class DiscordApi(RoleDiscordApi, Protocol):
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
