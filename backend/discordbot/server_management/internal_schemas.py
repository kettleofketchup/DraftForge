from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ManagementStateValue = Literal["disabled", "enabled", "revoking"]
OriginValue = Literal["created", "adopted"]
SyncOutcome = Literal["ok", "partial", "failed"]
RevocationStateValue = Literal["pending", "done", "bot_missing", "blocked"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Response(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class OrgList(_Response):
    org_ids: list[int] = Field(default_factory=list)
    revocation_ids: list[int] = Field(default_factory=list)


class LeaseResponse(_Response):
    acquired: bool
    lease_id: str | None = None
    generation: int = 0


class GenerationResponse(_Response):
    generation: int
    state: ManagementStateValue


class PlanCategory(_Response):
    channel_id: str
    state: Literal["active", "removing"]
    authorized_mask: int
    excluded_channel_ids: list[str] = Field(default_factory=list)
    approved_private_channel_ids: list[str] = Field(default_factory=list)
    lobby_channel_id: str | None = None


class SyncPlan(_Response):
    available: bool
    generation: int = 0
    state: ManagementStateValue | None = None
    guild_id: str | None = None
    admin_role_id: str | None = None
    staff_role_id: str | None = None
    admin_role_origin: OriginValue | None = None
    staff_role_origin: OriginValue | None = None
    admin_allow: int = 0
    staff_allow: int = 0
    desired_admin: list[str] = Field(default_factory=list)
    desired_staff: list[str] = Field(default_factory=list)
    skipped_unlinked: list[int] = Field(default_factory=list)
    skipped_unverified_link: list[int] = Field(default_factory=list)
    categories: list[PlanCategory] = Field(default_factory=list)


class CategoryResult(_Request):
    channel_id: str
    state: Literal["applied", "removed", "missing"]
    error: dict[str, Any] | None = None


class RoleMissing(_Request):
    admin: bool = False
    staff: bool = False


class HoldersRemaining(_Request):
    admin: int = 0
    staff: int = 0


class SyncResult(_Request):
    lease_id: str
    generation: int
    started_at: datetime
    finished_at: datetime
    state: SyncOutcome
    summary: dict[str, Any] = Field(default_factory=dict)
    role_missing: RoleMissing = Field(default_factory=RoleMissing)
    categories: list[CategoryResult] = Field(default_factory=list)
    holders_remaining: HoldersRemaining | None = None


class SyncResultResponse(_Response):
    accepted: bool
    requeue: bool = False
    state: ManagementStateValue | None = None


class RevocationPlan(_Response):
    available: bool
    revocation_id: int | None = None
    org_id: int | None = None
    guild_id: str | None = None
    role_id: str | None = None
    origin: OriginValue | None = None
    category_ids: list[str] = Field(default_factory=list)
    delete_role: bool = False
    reason: str | None = None


class RevocationResult(_Request):
    lease_id: str
    state: RevocationStateValue
    holders_remaining: int | None = None
    error: dict[str, Any] | None = None


class RevocationResultResponse(_Response):
    accepted: bool
    state: RevocationStateValue | None = None
