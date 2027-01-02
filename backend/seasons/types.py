from typing import Literal

SEASON_STATUSES: tuple[str, ...] = (
    "draft",
    "registration_open",
    "registration_closed",
    "regular_season",
    "playoffs",
    "completed",
    "cancelled",
)
SeasonStatusLiteral = Literal[
    "draft",
    "registration_open",
    "registration_closed",
    "regular_season",
    "playoffs",
    "completed",
    "cancelled",
]

SEASON_FORMATS: tuple[str, ...] = (
    "single_round_robin",
    "double_round_robin",
    "swiss",
)
SeasonFormatLiteral = Literal["single_round_robin", "double_round_robin", "swiss"]

POINTS_MODELS: tuple[str, ...] = ("game_points", "three_one_zero")
PointsModelLiteral = Literal["game_points", "three_one_zero"]

TIEBREAKERS: tuple[str, ...] = (
    "head_to_head",
    "game_diff",
    "game_wins",
    "buchholz_or_sb",
    "coin_flip_seed",
)
TiebreakerLiteral = Literal[
    "head_to_head", "game_diff", "game_wins", "buchholz_or_sb", "coin_flip_seed"
]
DEFAULT_TIEBREAKERS_ROUND_ROBIN: tuple[str, ...] = (
    "head_to_head",
    "game_diff",
    "buchholz_or_sb",
)
DEFAULT_TIEBREAKERS_SWISS: tuple[str, ...] = (
    "buchholz_or_sb",
    "game_diff",
    "head_to_head",
)

TEAM_STATUSES: tuple[str, ...] = ("pending", "approved", "rejected", "withdrawn")
TeamStatusLiteral = Literal["pending", "approved", "rejected", "withdrawn"]
ACTIVE_TEAM_STATUSES: tuple[str, ...] = ("pending", "approved")

MEMBER_ROLES: tuple[str, ...] = ("player", "substitute")
MemberRoleLiteral = Literal["player", "substitute"]

LEFT_REASONS: tuple[str, ...] = (
    "removed",
    "self_left",
    "team_withdrawn",
    "team_rejected",
    "forgotten",
    "merged",
)
LeftReasonLiteral = Literal[
    "removed", "self_left", "team_withdrawn", "team_rejected", "forgotten", "merged"
]

MATCH_STAGES: tuple[str, ...] = ("regular", "playoff")
MatchStageLiteral = Literal["regular", "playoff"]

MATCH_STATUSES: tuple[str, ...] = (
    "scheduled",
    "reported",
    "completed",
    "forfeit",
    "cancelled",
)
MatchStatusLiteral = Literal[
    "scheduled", "reported", "completed", "forfeit", "cancelled"
]

REPORT_RESPONSES: tuple[str, ...] = ("acknowledged", "disputed")
ReportResponseLiteral = Literal["", "acknowledged", "disputed"]

PROPOSAL_STATUSES: tuple[str, ...] = (
    "pending",
    "accepted",
    "declined",
    "withdrawn",
    "superseded",
)
ProposalStatusLiteral = Literal[
    "pending", "accepted", "declined", "withdrawn", "superseded"
]

SeasonMessageKeyLiteral = Literal[
    "season.team_approved",
    "season.team_rejected",
    "season.result_review",
    "season.reschedule_proposed",
    "season.reschedule_declined",
    "season.match_time_changed",
    "season.roster_added",
    "season.roster_removed",
    "season.match_reminder",
    "season.registration_open",
    "season.round_posted",
    "season.results_posted",
    "season.bracket_posted",
    "season.champion_posted",
]
SeasonMessageGroupLiteral = Literal["season_actions", "season_updates", "season_posts"]

NOTICE_STATUSES: tuple[str, ...] = ("pending", "done", "dropped", "failed")
CHANNEL_STATES: tuple[str, ...] = (
    "none",
    "pending",
    "sending",
    "sent",
    "uncertain",
    "failed",
)

NEXT_SLOTS: tuple[str, ...] = ("a", "b")
NextSlotLiteral = Literal["a", "b"]

MATCH_BEST_OF: tuple[int, ...] = (1, 2, 3)
MatchBestOfLiteral = Literal[1, 2, 3]
PLAYOFF_SIZES: tuple[int, ...] = (0, 2, 4, 8)
PlayoffSizeLiteral = Literal[0, 2, 4, 8]
PLAYOFF_BEST_OF: tuple[int, ...] = (1, 3, 5)
PlayoffBestOfLiteral = Literal[1, 3, 5]

SEASON_NAME_MAX = 100
SEASON_DESCRIPTION_MAX = 10000
TEMPLATE_NAME_MAX = 64
TEMPLATE_DESCRIPTION_MAX = 500
DIVISION_NAME_MAX = 64
TEAM_NAME_MAX = 64
TEAM_STATUS_REASON_MAX = 500
DISPUTE_REASON_MAX = 500
CANCEL_REASON_MAX = 500
TIMEZONE_MAX = 50
DISCORD_USERNAME_MAX = 32
LOG_ACTION_MAX = 50
NOTICE_MESSAGE_KEY_MAX = 64
NOTICE_KEY_MAX = 150
NOTICE_REASON_MAX = 64
NOTICE_TOKEN_MAX = 64
