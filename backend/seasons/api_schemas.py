from datetime import datetime, time
from typing import Annotated, Literal, Self
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    model_validator,
)
from pydantic_core import PydanticCustomError

from seasons.notices.schemas import NotificationConfig, OptionLiteral
from seasons.types import (
    CANCEL_REASON_MAX,
    DISCORD_USERNAME_MAX,
    DISPUTE_REASON_MAX,
    DIVISION_NAME_MAX,
    SEASON_DESCRIPTION_MAX,
    SEASON_NAME_MAX,
    TEAM_NAME_MAX,
    TEAM_STATUS_REASON_MAX,
    TEMPLATE_DESCRIPTION_MAX,
    TEMPLATE_NAME_MAX,
    TIMEZONE_MAX,
    MatchBestOfLiteral,
    MatchStageLiteral,
    MatchStatusLiteral,
    MemberRoleLiteral,
    PlayoffBestOfLiteral,
    PlayoffSizeLiteral,
    PointsModelLiteral,
    ProposalStatusLiteral,
    ReportResponseLiteral,
    SeasonFormatLiteral,
    SeasonMessageGroupLiteral,
    SeasonMessageKeyLiteral,
    SeasonStatusLiteral,
    TeamStatusLiteral,
    TiebreakerLiteral,
)


def _valid_timezone(value: str) -> str:
    if value not in available_timezones():
        raise PydanticCustomError("invalid_timezone", "Unknown timezone.")
    return value


def _naive_time(value: time) -> time:
    if value.tzinfo is not None:
        raise PydanticCustomError(
            "invalid_request", "Match time is local to the season timezone."
        )
    return value


def _unique_tiebreakers(value: list[str]) -> list[str]:
    if len(set(value)) != len(value):
        raise PydanticCustomError("invalid_request", "Tiebreakers must be unique.")
    return value


SeasonName = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, max_length=SEASON_NAME_MAX),
]
SeasonDescription = Annotated[
    str, StringConstraints(strict=True, max_length=SEASON_DESCRIPTION_MAX)
]
TemplateName = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=TEMPLATE_NAME_MAX
    ),
]
TemplateDescription = Annotated[
    str, StringConstraints(strict=True, max_length=TEMPLATE_DESCRIPTION_MAX)
]
DivisionName = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=DIVISION_NAME_MAX
    ),
]
Timezone = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, max_length=TIMEZONE_MAX),
    AfterValidator(_valid_timezone),
]
ObjectId = Annotated[StrictInt, Field(ge=1)]
RosterSize = Annotated[StrictInt, Field(ge=1, le=50)]
TeamMmrTotalCap = Annotated[StrictInt, Field(ge=1, le=500000)]
PlayerMmrCap = Annotated[StrictInt, Field(ge=1, le=20000)]
SwissRounds = Annotated[StrictInt, Field(ge=1, le=31)]
Weekday = Annotated[StrictInt, Field(ge=0, le=6)]
MatchTime = Annotated[time, AfterValidator(_naive_time)]
WindowDays = Annotated[StrictInt, Field(ge=0, le=14)]
DivisionOrder = Annotated[StrictInt, Field(ge=0, le=1000)]
Tiebreakers = Annotated[
    list[TiebreakerLiteral],
    Field(min_length=1, max_length=5),
    AfterValidator(_unique_tiebreakers),
]


class SeasonSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SeasonConfigIn(SeasonSchema):
    roster_min: RosterSize = 5
    roster_max: RosterSize = 7
    team_mmr_total_cap: TeamMmrTotalCap | None = None
    player_mmr_cap: PlayerMmrCap | None = None
    format: SeasonFormatLiteral = "single_round_robin"
    swiss_rounds: SwissRounds | None = None
    match_best_of: MatchBestOfLiteral = 2
    points_model: PointsModelLiteral = "game_points"
    tiebreakers: Tiebreakers | None = None
    match_weekday: Weekday = 0
    match_time: MatchTime = time(19, 0)
    timezone: Timezone | None = None
    reschedule_window_days: WindowDays = 3
    playoff_size: PlayoffSizeLiteral = 0
    playoff_best_of: PlayoffBestOfLiteral = 3


class SeasonCreate(SeasonConfigIn):
    template_id: ObjectId | None = None
    name: SeasonName = ""
    description: SeasonDescription = ""
    registration_opens_at: AwareDatetime | None = None
    registration_closes_at: AwareDatetime | None = None
    roster_lock_at: AwareDatetime | None = None
    season_starts_at: AwareDatetime | None = None


class SeasonTemplateWrite(SeasonConfigIn):
    name: TemplateName
    description: TemplateDescription = ""
    is_default: StrictBool = False
    # None keeps the stored config on PUT and means the defaults on POST.
    notifications: NotificationConfig | None = None


class SaveAsTemplate(SeasonSchema):
    name: TemplateName
    description: TemplateDescription = ""
    is_default: StrictBool = False
    notifications_enabled: StrictBool


SEASON_NULLABLE_FIELDS: frozenset[str] = frozenset(
    {
        "registration_opens_at",
        "registration_closes_at",
        "roster_lock_at",
        "season_starts_at",
        "team_mmr_total_cap",
        "player_mmr_cap",
        "swiss_rounds",
    }
)


class SeasonUpdate(SeasonSchema):
    name: SeasonName | None = None
    description: SeasonDescription | None = None
    registration_opens_at: AwareDatetime | None = None
    registration_closes_at: AwareDatetime | None = None
    roster_lock_at: AwareDatetime | None = None
    season_starts_at: AwareDatetime | None = None
    roster_min: RosterSize | None = None
    roster_max: RosterSize | None = None
    team_mmr_total_cap: TeamMmrTotalCap | None = None
    player_mmr_cap: PlayerMmrCap | None = None
    format: SeasonFormatLiteral | None = None
    swiss_rounds: SwissRounds | None = None
    match_best_of: MatchBestOfLiteral | None = None
    points_model: PointsModelLiteral | None = None
    tiebreakers: Tiebreakers | None = None
    match_weekday: Weekday | None = None
    match_time: MatchTime | None = None
    timezone: Timezone | None = None
    reschedule_window_days: WindowDays | None = None
    playoff_size: PlayoffSizeLiteral | None = None
    playoff_best_of: PlayoffBestOfLiteral | None = None

    @model_validator(mode="after")
    def no_null_for_required(self) -> Self:
        for field in self.model_fields_set - SEASON_NULLABLE_FIELDS:
            if getattr(self, field) is None:
                raise PydanticCustomError(
                    "invalid_request", "{field} cannot be null.", {"field": field}
                )
        return self


class TransitionRequest(SeasonSchema):
    to: SeasonStatusLiteral


class DivisionCreate(SeasonSchema):
    name: DivisionName
    order: DivisionOrder | None = None
    team_mmr_total_cap: TeamMmrTotalCap | None = None
    player_mmr_cap: PlayerMmrCap | None = None


class DivisionUpdate(SeasonSchema):
    name: DivisionName | None = None
    order: DivisionOrder | None = None
    team_mmr_total_cap: TeamMmrTotalCap | None = None
    player_mmr_cap: PlayerMmrCap | None = None

    @model_validator(mode="after")
    def no_null_for_required(self) -> Self:
        for field in self.model_fields_set & {"name", "order"}:
            if getattr(self, field) is None:
                raise PydanticCustomError(
                    "invalid_request", "{field} cannot be null.", {"field": field}
                )
        return self


class SeasonSettingsBody(SeasonSchema):
    enabled: StrictBool


class SeasonSettingsOut(SeasonSchema):
    enabled: bool


class DivisionOut(SeasonSchema):
    pk: int
    name: str
    order: int
    is_default: bool
    team_mmr_total_cap: int | None
    player_mmr_cap: int | None


class ViewerBlock(SeasonSchema):
    pk: int | None
    can_manage: bool
    can_staff: bool
    team_id: int | None
    is_captain: bool
    can_register: bool
    roster_locked: bool


class SeasonConfigOut(SeasonSchema):
    roster_min: int
    roster_max: int
    team_mmr_total_cap: int | None
    player_mmr_cap: int | None
    format: SeasonFormatLiteral
    swiss_rounds: int | None
    match_best_of: MatchBestOfLiteral
    points_model: PointsModelLiteral
    tiebreakers: list[TiebreakerLiteral]
    match_weekday: int
    match_time: time
    timezone: str
    reschedule_window_days: int
    playoff_size: PlayoffSizeLiteral
    playoff_best_of: PlayoffBestOfLiteral


class SeasonTemplateOut(SeasonConfigOut):
    pk: int
    league_id: int
    name: str
    description: str
    is_default: bool
    notifications: NotificationConfig
    created_at: datetime
    updated_at: datetime


class SeasonTemplateListOut(SeasonSchema):
    results: list[SeasonTemplateOut]


class NotificationCatalogItem(SeasonSchema):
    key: SeasonMessageKeyLiteral
    label: str
    description: str
    group: SeasonMessageGroupLiteral
    mutable: bool
    options: list[OptionLiteral]
    placeholders: list[str]


class NotificationOptionsOut(SeasonSchema):
    catalog: list[NotificationCatalogItem]
    defaults: NotificationConfig
    discord_linked: bool


class NoticeProblem(SeasonSchema):
    message_key: SeasonMessageKeyLiteral
    # "uncertain": Discord may or may not have posted it.
    reason: Literal["failed", "uncertain"]
    at: datetime


class SeasonNotificationsOut(SeasonSchema):
    config: NotificationConfig
    # The latest channel posts that failed or may have failed, newest first.
    problems: list[NoticeProblem]


class MyNotificationsBody(SeasonSchema):
    updates_muted: StrictBool


class MyNotificationsOut(SeasonSchema):
    updates_muted: bool
    can_mute: bool
    always_sent: list[str]


class SeasonDetail(SeasonConfigOut):
    pk: int
    league_id: int
    number: int
    name: str
    description: str
    status: SeasonStatusLiteral
    registration_opens_at: datetime | None
    registration_closes_at: datetime | None
    roster_lock_at: datetime | None
    season_starts_at: datetime | None
    divisions: list[DivisionOut]
    team_count: int
    current_round: int | None
    viewer: ViewerBlock


class TeamSlimOut(SeasonSchema):
    pk: int
    name: str
    status: TeamStatusLiteral


class SeasonListItem(SeasonSchema):
    pk: int
    number: int
    name: str
    status: SeasonStatusLiteral
    registration_closes_at: datetime | None
    season_starts_at: datetime | None
    format: SeasonFormatLiteral
    team_count: int
    current_round: int | None
    total_regular_rounds: int | None
    viewer_can_register: bool
    champion: TeamSlimOut | None


class LeagueSeasonsViewer(SeasonSchema):
    can_manage: bool


class SeasonListOut(SeasonSchema):
    viewer: LeagueSeasonsViewer
    results: list[SeasonListItem]


TeamName = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=TEAM_NAME_MAX
    ),
]
DiscordUsername = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
        max_length=DISCORD_USERNAME_MAX,
    ),
]
DecisionReason = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, max_length=TEAM_STATUS_REASON_MAX
    ),
]


class MemberRef(SeasonSchema):
    user_id: ObjectId | None = None
    discord_username: DiscordUsername | None = None

    @model_validator(mode="after")
    def exactly_one(self) -> Self:
        if (self.user_id is None) == (self.discord_username is None):
            raise PydanticCustomError(
                "invalid_request",
                "Give exactly one of user_id or discord_username.",
            )
        return self


class MemberRefWithRole(MemberRef):
    role: MemberRoleLiteral = "player"


class TeamRegistration(SeasonSchema):
    name: TeamName
    members: list[MemberRefWithRole] = Field(default_factory=list, max_length=50)


class MemberAdd(MemberRef):
    role: MemberRoleLiteral = "player"
    override_mmr_cap: StrictBool = False


class MemberRoleChange(SeasonSchema):
    role: MemberRoleLiteral
    override_mmr_cap: StrictBool = False


class TeamRename(SeasonSchema):
    name: TeamName | None = None
    captain_user_id: ObjectId | None = None

    @model_validator(mode="after")
    def something_to_change(self) -> Self:
        if self.name is None and self.captain_user_id is None:
            raise PydanticCustomError(
                "invalid_request", "Give a new name or a new captain."
            )
        return self


class TeamDecision(SeasonSchema):
    status: Literal["approved", "rejected"]
    reason: DecisionReason = ""
    division_id: ObjectId | None = None
    override_mmr_cap: StrictBool = False


class DivisionAssign(SeasonSchema):
    division_id: ObjectId


class UserSlimOut(SeasonSchema):
    pk: int
    username: str
    nickname: str | None
    avatar: str | None
    avatarUrl: str | None
    discordId: str | None
    discordNickname: str | None


class MemberOut(SeasonSchema):
    user: UserSlimOut | None
    role: MemberRoleLiteral
    league_mmr: int | None
    is_league_member: bool | None


class SeasonTeamOut(SeasonSchema):
    pk: int
    name: str
    status: TeamStatusLiteral
    status_reason: str
    division_id: int | None
    seed: int | None
    captain: UserSlimOut | None
    members: list[MemberOut] | None
    team_mmr_total_cap: int | None
    player_mmr_cap: int | None
    total_mmr: int | None
    average_mmr: int | None
    max_member_mmr: int | None
    mmr_unknown_count: int | None
    registered_at: datetime


class EligibleUserOut(UserSlimOut):
    league_mmr: int | None


class EligibleUsersOut(SeasonSchema):
    mode: Literal["search", "exact"]
    results: list[EligibleUserOut]


class ScheduleGenerate(SeasonSchema):
    round: Annotated[StrictInt, Field(ge=1, le=64)] | None = None


class GameOut(SeasonSchema):
    number: int
    winner_id: int
    steam_match_id: int | None


STEAM_MATCH_ID_MAX = 2**63 - 1


class ReportedGame(SeasonSchema):
    winner_team_id: ObjectId
    steam_match_id: Annotated[StrictInt, Field(ge=1, le=STEAM_MATCH_ID_MAX)] | None = (
        None
    )


MAX_GAMES = 7
DisputeReason = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, max_length=DISPUTE_REASON_MAX
    ),
]
CancelReason = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=CANCEL_REASON_MAX
    ),
]
ReportedGames = Annotated[list[ReportedGame], Field(min_length=1, max_length=MAX_GAMES)]


class ReportRequest(SeasonSchema):
    games: ReportedGames


class ReportResponseRequest(SeasonSchema):
    agree: StrictBool
    reason: DisputeReason = ""


class ResultRequest(SeasonSchema):
    games: Annotated[list[ReportedGame], Field(max_length=MAX_GAMES)] = Field(
        default_factory=list
    )
    forfeit_by: ObjectId | None = None
    double_forfeit: StrictBool = False

    @model_validator(mode="after")
    def exactly_one_outcome(self) -> Self:
        chosen = [bool(self.games), self.forfeit_by is not None, self.double_forfeit]
        if sum(chosen) != 1:
            raise PydanticCustomError(
                "invalid_result",
                "Give exactly one of games, forfeit_by or double_forfeit.",
            )
        return self


class CancelRequest(SeasonSchema):
    reason: CancelReason


class RescheduleRequest(SeasonSchema):
    proposed_at: AwareDatetime


class RescheduleRespond(SeasonSchema):
    accept: StrictBool


class ScheduleSet(SeasonSchema):
    scheduled_at: AwareDatetime


class ProposalOut(SeasonSchema):
    pk: int
    match_id: int
    proposed_at: datetime
    proposed_by_team_id: int
    status: ProposalStatusLiteral
    created_at: datetime
    responded_at: datetime | None


class MatchViewerOut(SeasonSchema):
    can_staff: bool
    can_report: bool
    can_respond: bool
    can_propose_reschedule: bool
    can_respond_reschedule: bool
    can_withdraw_reschedule: bool


class PendingReschedule(SeasonSchema):
    pk: int
    proposed_at: datetime
    proposed_by_team_id: int


class SeasonMatchOut(SeasonSchema):
    pk: int
    stage: MatchStageLiteral
    round: int
    position: int
    division_id: int
    best_of: int
    team_a: TeamSlimOut | None
    team_b: TeamSlimOut | None
    scheduled_at: datetime | None
    default_slot_at: datetime | None
    status: MatchStatusLiteral
    team_a_wins: int
    team_b_wins: int
    winner_id: int | None
    forfeit_by_id: int | None
    double_forfeit: bool
    games: list[GameOut]
    reported_games: list[ReportedGame] | None
    pending_reschedule: PendingReschedule | None
    reported_by_team_id: int | None
    report_response: ReportResponseLiteral | None
    report_dispute_reason: str | None
    viewer: MatchViewerOut


class StandingsRowOut(SeasonSchema):
    rank: int
    team: TeamSlimOut
    withdrawn: bool
    played: int
    wins: int
    draws: int
    losses: int
    game_wins: int
    game_losses: int
    game_diff: int
    points: int
    byes: int
    tiebreak: dict[str, float]


class StandingsDivisionOut(SeasonSchema):
    division_id: int
    rows: list[StandingsRowOut]


class StandingsOut(SeasonSchema):
    divisions: list[StandingsDivisionOut]


class MmrCapViolationOut(SeasonSchema):
    cap_kind: Literal["team_total", "player_max"]
    limit: int
    actual: int | None
    member_user_id: int | None


class SeasonErrorOut(SeasonSchema):
    detail: str
    code: str
    mmr_cap: MmrCapViolationOut | None = None


class SeasonApi(SeasonSchema):
    settings_body: SeasonSettingsBody
    settings: SeasonSettingsOut
    season_create: SeasonCreate
    season_update: SeasonUpdate
    transition_request: TransitionRequest
    division_create: DivisionCreate
    division_update: DivisionUpdate
    division: DivisionOut
    season_detail: SeasonDetail
    season_list: SeasonListOut
    template_write: SeasonTemplateWrite
    save_as_template: SaveAsTemplate
    template_list: SeasonTemplateListOut
    notification_options: NotificationOptionsOut
    season_notifications: SeasonNotificationsOut
    my_notifications_body: MyNotificationsBody
    my_notifications: MyNotificationsOut
    member_ref: MemberRef
    team_registration: TeamRegistration
    member_add: MemberAdd
    member_role_change: MemberRoleChange
    team_rename: TeamRename
    team_decision: TeamDecision
    division_assign: DivisionAssign
    season_team: SeasonTeamOut
    eligible_users: EligibleUsersOut
    schedule_generate: ScheduleGenerate
    season_match: SeasonMatchOut
    report_request: ReportRequest
    report_response_request: ReportResponseRequest
    result_request: ResultRequest
    cancel_request: CancelRequest
    reschedule_request: RescheduleRequest
    reschedule_respond: RescheduleRespond
    schedule_set: ScheduleSet
    proposal: ProposalOut
    standings: StandingsOut
    error: SeasonErrorOut
