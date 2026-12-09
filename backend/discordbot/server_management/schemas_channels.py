from datetime import datetime
from typing import Literal

from pydantic import Field

from discordbot.server_management.schemas import (
    ChannelRef,
    DiscordServerManagementApi,
    Snowflake,
    _Request,
    _Response,
)

ScopeKind = Literal["tournament", "event"]
JobKind = Literal["create", "remove", "move_to_teams", "move_to_lobby"]
JobStateValue = Literal["queued", "running", "done", "partial", "failed"]
MoveDirection = Literal["to_teams", "to_lobby"]
MoveOutcomeValue = Literal[
    "moved",
    "not_in_voice",
    "not_in_guild",
    "outside_category",
    "no_discord",
    "no_team_channel",
    "no_lobby",
    "bot_cannot_move_here",
    "failed",
]
TeamChannelKind = Literal["team_voice", "lobby_voice"]
TeamChannelState = Literal[
    "creating", "active", "pending_delete", "deleted", "missing", "abandoned"
]


class MoveOutcome(_Response):
    user_pk: int
    outcome: MoveOutcomeValue
    detail: str | None = None


class ChannelJobOutcome(_Response):
    outcome: str
    record_id: int | None = None
    kind: TeamChannelKind | None = None
    team_pk: int | None = None
    event_team_pk: int | None = None
    channel_id: str | None = None
    name: str | None = None
    unclaimed_same_name: str | None = None
    unmute_failed: list[int] = Field(default_factory=list)


class JobStatus(_Response):
    job_id: str
    kind: JobKind
    state: JobStateValue
    progress: int | None = None
    total: int | None = None
    error: str | None = None
    moves: list[MoveOutcome] = Field(default_factory=list)
    channels: list[ChannelJobOutcome] = Field(default_factory=list)


class JobAccepted(_Response):
    job_id: str


class TeamChannelMember(_Response):
    user_pk: int
    linked: bool


class TeamChannelTeam(_Response):
    team_pk: int | None = None
    event_team_pk: int | None = None
    name: str
    size: int
    record_id: int | None = None
    members: list[TeamChannelMember] = Field(default_factory=list)


class TeamChannelRecord(_Response):
    id: int
    kind: TeamChannelKind
    state: TeamChannelState
    name: str
    channel_id: str | None = None
    parent_id: str
    user_limit: int
    team_pk: int | None = None
    event_team_pk: int | None = None
    delete_after: datetime | None = None
    delete_attempts: int = 0
    last_error: str | None = None


class TeamChannelCategory(_Response):
    id: int
    channel_id: str
    name: str
    lobby_channel_id: str | None = None


class TeamChannelsResponse(_Response):
    scope_kind: ScopeKind
    scope_id: int
    enabled: bool
    can_manage: bool
    in_progress: bool
    category_id: str | None = None
    lobby: ChannelRef | None = None
    categories: list[TeamChannelCategory] = Field(default_factory=list)
    teams: list[TeamChannelTeam] = Field(default_factory=list)
    records: list[TeamChannelRecord] = Field(default_factory=list)
    job: JobStatus | None = None


class CreateTeamChannelsRequest(_Request):
    category_id: Snowflake
    create_lobby: bool = False


class MoveRequest(_Request):
    direction: MoveDirection


class DiscordTeamChannelsApi(DiscordServerManagementApi):
    team_channels: TeamChannelsResponse
    create_team_channels: CreateTeamChannelsRequest
    move: MoveRequest
    job_accepted: JobAccepted
    job_status: JobStatus
