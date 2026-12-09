"""Public server-management API models (exported to Zod). No Django imports."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from discordbot.permissions.flags import PermissionFlag

Snowflake = Annotated[str, StringConstraints(pattern=r"^\d{17,20}$")]
RoleName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
ManagementState = Literal["disabled", "enabled", "revoking"]
SyncStateValue = Literal["idle", "queued", "running", "ok", "partial", "failed"]
Origin = Literal["created", "adopted"]
CategoryState = Literal["active", "removing", "missing"]
Slot = Literal["admin", "staff"]
SetupStatus = Literal["ok", "missing"]

ServerManagementErrorCode = Literal[
    "not_permitted",
    "not_found",
    "role_already_set",
    "role_being_revoked",
    "role_has_denies",
    "unknown_id",
    "management_disabled",
    "bot_missing",
    "stale_config",
    "unverified_guild",
    "setup_incomplete",
    "discord_authority_required",
    "discord_account_unlinked",
    "discord_account_unverified",
    "role_has_permissions",
    "role_has_overwrites",
    "role_managed",
    "role_held_by_bot",
    "role_above_bot",
    "role_in_use",
    "confirm_required",
    "sync_in_progress",
    "not_category",
    "category_limit",
    "category_full",
    "category_in_use",
    "category_not_empty",
    "guild_channel_limit",
    "guild_role_limit",
    "discord_error",
    "rate_limited",
    "invalid_request",
    "job_in_progress",
    "no_lobby",
    "enqueue_failed",
    "invalid_permissions",
]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_mode_override="validation")


class _Response(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class ChannelRef(_Response):
    id: str
    name: str


class SetupItem(_Response):
    status: SetupStatus
    reason: str | None = None


class SetupChecklist(_Response):
    verified_guild: SetupItem
    server_bits: SetupItem
    admin_role: SetupItem
    staff_role: SetupItem
    category: SetupItem


class RoleSlotConfig(_Response):
    id: str | None = None
    name: str
    origin: Origin | None = None
    missing: bool = False
    permissions: list[PermissionFlag] = Field(default_factory=list)


class ManagedCategoryConfig(_Response):
    id: int
    channel_id: str
    name: str
    state: CategoryState
    origin: Origin
    authorized_permissions: list[PermissionFlag] = Field(default_factory=list)
    bits_not_authorized: list[PermissionFlag] = Field(default_factory=list)
    excluded_channels: list[ChannelRef] = Field(default_factory=list)
    lobby_channel_id: str | None = None
    last_applied_at: datetime | None = None


class SyncStatus(_Response):
    state: SyncStateValue
    generation: int
    requested_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    summary: dict[str, Any] = Field(default_factory=dict)


class RoleMembersPreview(_Response):
    linked: int
    unlinked: int
    unverified_link: int


class Viewer(_Response):
    can_manage: bool


class ServerManagementConfig(_Response):
    enabled: bool
    state: ManagementState
    guild_id: str | None = None
    verified: bool
    stale: bool
    verified_at: datetime | None = None
    admin_role: RoleSlotConfig
    staff_role: RoleSlotConfig
    categories: list[ManagedCategoryConfig] = Field(default_factory=list)
    sync: SyncStatus
    role_members_preview: RoleMembersPreview
    setup: SetupChecklist
    viewer: Viewer


class ServerManagementPatch(_Request):
    enabled: bool | None = None
    admin_role_name: RoleName | None = None
    staff_role_name: RoleName | None = None
    admin_permissions: list[PermissionFlag] | None = None
    staff_permissions: list[PermissionFlag] | None = None


class SetRoleRequest(_Request):
    which: Slot
    mode: Literal["create", "adopt"]
    role_id: Snowflake | None = None
    clear_permissions: bool = False
    confirm: bool = False

    @model_validator(mode="after")
    def _adopt_needs_role(self) -> Self:
        if self.mode == "adopt" and self.role_id is None:
            raise ValueError("role_id is required to adopt a role")
        return self


class AddCategoryRequest(_Request):
    mode: Literal["create", "adopt"]
    name: RoleName | None = None
    channel_id: Snowflake | None = None
    confirm: bool = False

    @model_validator(mode="after")
    def _mode_fields(self) -> Self:
        if self.mode == "create" and self.name is None:
            raise ValueError("name is required to create a category")
        if self.mode == "adopt" and self.channel_id is None:
            raise ValueError("channel_id is required to adopt a category")
        return self


class UpdateCategoryRequest(_Request):
    lobby_channel_id: Snowflake | None


class IncludeChannelRequest(_Request):
    channel_id: Snowflake


class SyncQueued(_Response):
    sync_state: Literal["queued"] = "queued"


class ConfirmRequired(_Response):
    existing_member_count: int | None = None
    bits_to_clear: list[PermissionFlag] | None = None
    excluded_channels: list[ChannelRef] | None = None
    replaced_overwrites: list[ChannelRef] | None = None
    unauthorized_bits: list[PermissionFlag] | None = None


class ServerManagementError(_Response):
    detail: str
    code: ServerManagementErrorCode
    discord_code: int | None = None
    retry_after: float | None = None
    missing: list[str] | None = None
    channels: list[str] | None = None
    confirm: ConfirmRequired | None = None
    errors: list[dict[str, Any]] | None = None


class ManagementDraft(_Request):
    admin_role_id: Snowflake | None = None
    staff_role_id: Snowflake | None = None
    admin_permissions: list[PermissionFlag] | None = Field(default=None, max_length=50)
    staff_permissions: list[PermissionFlag] | None = Field(default=None, max_length=50)
    category_ids: list[Snowflake] | None = Field(default=None, max_length=5)


class ManagementChecksRequest(ManagementDraft):
    refresh: bool = False


class DiscordServerManagementApi(BaseModel):
    config: ServerManagementConfig
    patch: ServerManagementPatch
    set_role: SetRoleRequest
    add_category: AddCategoryRequest
    update_category: UpdateCategoryRequest
    include_channel: IncludeChannelRequest
    sync_queued: SyncQueued
    error: ServerManagementError
    checks_request: ManagementChecksRequest
