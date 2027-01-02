from pydantic import ValidationError as PydanticValidationError
from rest_framework.exceptions import (
    APIException,
    PermissionDenied,
    Throttled,
    ValidationError,
)

from seasons.services.mmr_caps import CapKind, CapViolation

INVALID_REQUEST = "invalid_request"
TOO_LONG = "too_long"
INVALID_TIMEZONE = "invalid_timezone"
INVALID_DATES = "invalid_dates"
INVALID_ROSTER_SIZE = "invalid_roster_size"
SWISS_ROUNDS_REQUIRED = "swiss_rounds_required"
SEASON_FROZEN = "season_frozen"
BAD_TRANSITION = "bad_transition"
SEASON_NOT_DELETABLE = "season_not_deletable"
DIVISION_NOT_EMPTY = "division_not_empty"
DIVISION_NAME_TAKEN = "division_name_taken"
DEFAULT_DIVISION = "default_division"
REGISTRATION_CLOSED = "registration_closed"
ALREADY_ON_TEAM = "already_on_team"
MEMBER_NOT_ELIGIBLE = "member_not_eligible"
ROSTER_SIZE = "roster_size"
MMR_CAP_EXCEEDED = "mmr_cap_exceeded"
TEAM_NAME_TAKEN = "team_name_taken"
TEAM_NOT_PENDING = "team_not_pending"
TEAM_CLOSED = "team_closed"
CAPTAIN_CANNOT_LEAVE = "captain_cannot_leave"
CAPTAIN_MUST_PLAY = "captain_must_play"
INVALID_DIVISION = "invalid_division"
THROTTLED = "throttled"
START_DATE_REQUIRED = "start_date_required"
TEAMS_PENDING = "teams_pending"
NOT_ENOUGH_TEAMS = "not_enough_teams"
SWISS_ROUNDS_TOO_MANY = "swiss_rounds_too_many"
PLAYOFFS_UNBUILDABLE = "playoffs_unbuildable"
NOT_REGULAR_SEASON = "not_regular_season"
ROUND_INCOMPLETE = "round_incomplete"
ALREADY_GENERATED = "already_generated"
SCHEDULE_COMPLETE = "schedule_complete"
INVALID_RESULT = "invalid_result"
MATCH_NOT_READY = "match_not_ready"
MATCH_CLOSED = "match_closed"
NOT_SCHEDULED = "not_scheduled"
TOO_EARLY = "too_early"
ALREADY_RESPONDED = "already_responded"
REASON_REQUIRED = "reason_required"
BRACKET_LOCKED = "bracket_locked"
ROUNDS_REMAINING = "rounds_remaining"
MATCHES_OPEN = "matches_open"
WINDOW_VIOLATION = "window_violation"
PROPOSAL_PENDING = "proposal_pending"
PROPOSAL_CLOSED = "proposal_closed"
TEMPLATE_NAME_TAKEN = "template_name_taken"
TEMPLATE_LIMIT = "template_limit"
UNKNOWN_TEMPLATE = "unknown_template"
DISCORD_NOT_LINKED = "discord_not_linked"
DISCORD_UNAVAILABLE = "discord_unavailable"
UNKNOWN_CHANNEL = "unknown_channel"
UNKNOWN_ROLE = "unknown_role"

NOT_LEAGUE_ELIGIBLE = "not_league_eligible"
ROSTER_LOCKED = "roster_locked"
CONFLICT_OF_INTEREST = "conflict_of_interest"
NOT_CAPTAIN = "not_captain"
MMR_OVERRIDE_FORBIDDEN = "mmr_override_forbidden"

FORBIDDEN_CODES: frozenset[str] = frozenset(
    {
        NOT_LEAGUE_ELIGIBLE,
        ROSTER_LOCKED,
        CONFLICT_OF_INTEREST,
        NOT_CAPTAIN,
        MMR_OVERRIDE_FORBIDDEN,
    }
)

_PYDANTIC_CODES: dict[str, str] = {"string_too_long": TOO_LONG}

MMR_CAP_DETAIL: dict[CapKind, str] = {
    "team_total": "This change would put the team over the team MMR total cap.",
    "player_max": "This change would put a member above the maximum player MMR.",
}


def season_error(code: str, detail: str) -> ValidationError:
    return ValidationError({"detail": detail, "code": code})


def season_denied(code: str, detail: str) -> PermissionDenied:
    return PermissionDenied({"detail": detail, "code": code})


def season_unavailable(code: str, detail: str) -> APIException:
    exc = APIException({"detail": detail, "code": code})
    exc.status_code = 503
    return exc


def season_throttled(wait: float | None) -> Throttled:
    exc = Throttled(wait=wait)
    exc.detail = {
        "detail": "Too many member lookups. Try again shortly.",
        "code": THROTTLED,
    }
    return exc


def mmr_cap_error(violation: CapViolation, *, reveal: bool) -> ValidationError:
    exc = ValidationError()
    exc.detail = {
        "detail": MMR_CAP_DETAIL[violation.kind],
        "code": MMR_CAP_EXCEEDED,
        "mmr_cap": {
            "cap_kind": violation.kind,
            "limit": violation.limit,
            "actual": violation.actual if reveal else None,
            "member_user_id": violation.member_user_id,
        },
    }
    return exc


def from_pydantic(error: PydanticValidationError) -> ValidationError:
    first = error.errors(include_url=False, include_input=False)[0]
    kind = str(first["type"])
    code = _PYDANTIC_CODES.get(kind, kind if kind.startswith("invalid_") else None)
    field = ".".join(str(part) for part in first["loc"])
    message = str(first["msg"])
    detail = f"{field}: {message}" if field else message
    return season_error(code or INVALID_REQUEST, detail)
