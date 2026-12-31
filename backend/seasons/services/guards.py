from rest_framework.exceptions import APIException, NotAuthenticated, PermissionDenied

from seasons import errors
from seasons.models import Season, SeasonMatch
from seasons.models.choices import SeasonStatus
from seasons.permissions import MatchViewer

LIVE_SEASON_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.REGULAR_SEASON, SeasonStatus.PLAYOFFS}
)


def season_live_error(season: Season, detail: str) -> APIException | None:
    if season.status not in LIVE_SEASON_STATUSES:
        return errors.season_error(errors.SEASON_FROZEN, detail)
    return None


def match_ready_error(match: SeasonMatch) -> APIException | None:
    if match.team_a_id is None or match.team_b_id is None:
        return errors.season_error(
            errors.MATCH_NOT_READY, "Both teams of this match are not known yet."
        )
    return None


def match_closed_error() -> APIException:
    return errors.season_error(
        errors.MATCH_CLOSED, "This match is not open for that action."
    )


def staff_denial(viewer: MatchViewer, match: SeasonMatch) -> APIException | None:
    if not viewer.authenticated:
        return NotAuthenticated()
    if viewer.admin:
        return None
    if not viewer.staff:
        return PermissionDenied()
    if viewer.conflicted(match):
        return errors.season_denied(
            errors.CONFLICT_OF_INTEREST,
            "You play on one of these teams; another staff member must decide.",
        )
    return None


def raise_if(error: APIException | None) -> None:
    if error is not None:
        raise error


def lock_match(match: SeasonMatch) -> SeasonMatch:
    season = (
        Season.objects.select_for_update()
        .select_related("league")
        .get(pk=match.season_id)
    )
    locked = SeasonMatch.objects.select_for_update().get(pk=match.pk)
    locked.season = season
    return locked
