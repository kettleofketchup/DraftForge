from pydantic import ValidationError as PydanticValidationError
from rest_framework.exceptions import PermissionDenied, ValidationError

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


def season_error(code: str, detail: str) -> ValidationError:
    return ValidationError({"detail": detail, "code": code})


def season_denied(code: str, detail: str) -> PermissionDenied:
    return PermissionDenied({"detail": detail, "code": code})


def from_pydantic(error: PydanticValidationError) -> ValidationError:
    first = error.errors(include_url=False, include_input=False)[0]
    kind = str(first["type"])
    code = _PYDANTIC_CODES.get(kind, kind if kind.startswith("invalid_") else None)
    field = ".".join(str(part) for part in first["loc"])
    message = str(first["msg"])
    detail = f"{field}: {message}" if field else message
    return season_error(code or INVALID_REQUEST, detail)
