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
    managed_channels: list[str] = Field(default_factory=list)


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


ScopeKind = Literal["tournament", "event"]
ChannelKind = Literal["team_voice", "lobby_voice"]
RecordState = Literal[
    "creating", "active", "pending_delete", "deleted", "missing", "abandoned"
]
JobState = Literal["queued", "running", "done", "partial", "failed"]


class ClaimResult(_Response):
    claimed: list[int] = Field(default_factory=list)
    exists: list[int] = Field(default_factory=list)
    lobby_claim: int | None = None


class ChannelPlanMember(_Response):
    user_pk: int
    discord_id: str | None = None


class ChannelPlanTeam(_Response):
    team_pk: int | None = None
    event_team_pk: int | None = None
    record_id: int | None = None
    name: str
    size: int
    members: list[ChannelPlanMember] = Field(default_factory=list)


class ChannelPlanRecord(_Response):
    id: int
    channel_id: str | None = None
    kind: ChannelKind
    state: str
    name: str
    delete_attempts: int = 0
    guild_id: str = ""
    parent_id: str = ""
    team_pk: int | None = None
    event_team_pk: int | None = None
    user_limit: int = 0
    claimed_at: datetime | None = None


class RoleOverwrite(_Response):
    role_id: str
    allow: int


class ChannelPlan(_Response):
    available: bool
    guild_id: str | None = None
    category_id: str | None = None
    lobby_channel_id: str | None = None
    teams: list[ChannelPlanTeam] = Field(default_factory=list)
    records: list[ChannelPlanRecord] = Field(default_factory=list)
    scope_name: str = ""
    managed_category_ids: list[str] = Field(default_factory=list)
    excluded_channel_ids: list[str] = Field(default_factory=list)
    recorded_channel_ids: list[str] = Field(default_factory=list)
    role_overwrites: list[RoleOverwrite] = Field(default_factory=list)


class RecordUpdate(_Request):
    id: int
    state: RecordState
    channel_id: str | None = None
    name: str | None = None
    delete_after: datetime | None = None
    delete_attempts: int | None = None
    last_error: dict[str, Any] | None = None


class RecordUpdates(_Request):
    updates: list[RecordUpdate] = Field(max_length=200)


class RecordUpdateResponse(_Response):
    applied: list[int] = Field(default_factory=list)
    rejected: list[int] = Field(default_factory=list)


class DueCleanup(_Response):
    records: list[ChannelPlanRecord] = Field(default_factory=list)
    members: dict[int, list[ChannelPlanMember]] = Field(default_factory=dict)
    managed_category_ids: dict[str, list[str]] = Field(default_factory=dict)
    excluded_channel_ids: dict[str, list[str]] = Field(default_factory=dict)
    lease_id: str | None = None


class OccupancyChannel(_Request):
    channel_id: str
    member_ids: list[str] = Field(default_factory=list, max_length=5000)


class OccupancyReport(_Request):
    guild_id: str
    channels: list[OccupancyChannel] = Field(max_length=500)


class OccupancyReportResponse(_Response):
    stored: int


class OccupancyEntry(_Response):
    member_count: int
    observed_at: datetime


class OccupancyResponse(_Response):
    channels: dict[str, OccupancyEntry | None] = Field(default_factory=dict)


class JobUpdate(_Request):
    state: JobState
    progress: int | None = None
    total: int | None = None
    report: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
    release_scope: bool = False
