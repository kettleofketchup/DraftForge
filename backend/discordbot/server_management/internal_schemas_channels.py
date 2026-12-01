from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, Field

from discordbot.server_management.internal_schemas import _Request, _Response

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
    creation_started: bool = False
    delete_intent: Literal["manual", "owner"] | None = None


class RoleOverwrite(_Response):
    role_id: str
    allow: int


class ChannelEpoch(_Response):
    org_id: int
    management_id: int
    guild_id: str
    generation: int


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
    approved_private_channel_ids: list[str] = Field(default_factory=list)
    recorded_channel_ids: list[str] = Field(default_factory=list)
    role_overwrites: list[RoleOverwrite] = Field(default_factory=list)
    epoch: ChannelEpoch | None = None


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
    approved_private_channel_ids: dict[str, list[str]] = Field(default_factory=dict)
    lease_id: str | None = None
    epochs: dict[int, ChannelEpoch] = Field(default_factory=dict)


class OccupancyChannel(_Request):
    channel_id: str
    member_ids: list[str] = Field(default_factory=list, max_length=5000)


class OccupancyReport(_Request):
    guild_id: str
    channels: list[OccupancyChannel] = Field(max_length=500)
    available: bool = True
    observed_at: AwareDatetime | None = None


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


class WriteFenceRequest(_Request):
    epoch: ChannelEpoch
    lease_id: str
    category_ids: list[str] = Field(min_length=1, max_length=5)


class WriteFenceResponse(_Response):
    allowed: bool
