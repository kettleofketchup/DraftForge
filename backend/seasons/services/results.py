from datetime import datetime
from typing import Any

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotAuthenticated, PermissionDenied

from seasons import errors
from seasons.api_schemas import ReportedGame, ResultRequest
from seasons.engine.results import InvalidResult, validate_games
from seasons.log_actions import SeasonLogAction
from seasons.models import Season, SeasonGame, SeasonMatch
from seasons.models.choices import (
    MatchStage,
    MatchStatus,
    ReportResponse,
    SeasonStatus,
    TeamStatus,
)
from seasons.permissions import MatchViewer, build_match_viewer
from seasons.services.audit import Actor, actor_id, log_season
from seasons.services.reschedule import supersede_pending
from seasons.services.withdrawal import apply_forfeit, clear_report
from telemetry.logging import get_logger

log = get_logger(__name__)

LIVE_SEASON_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.REGULAR_SEASON, SeasonStatus.PLAYOFFS}
)
OPEN_STATUSES: frozenset[str] = frozenset({MatchStatus.SCHEDULED, MatchStatus.REPORTED})
DECIDED_STATUSES: frozenset[str] = frozenset(
    {MatchStatus.COMPLETED, MatchStatus.FORFEIT}
)
RESULT_FIELDS: list[str] = [
    "status",
    "team_a_wins",
    "team_b_wins",
    "winner",
    "forfeit_by",
    "double_forfeit",
    "reported_games",
    "reported_by_team",
    "reported_by",
    "reported_at",
    "report_response",
    "report_dispute_reason",
    "confirmed_by",
    "confirmed_at",
]


def _season_error(season: Season) -> APIException | None:
    if season.status not in LIVE_SEASON_STATUSES:
        return errors.season_error(
            errors.SEASON_FROZEN, "Results can only change while the season is live."
        )
    return None


def _ready_error(match: SeasonMatch) -> APIException | None:
    if match.team_a_id is None or match.team_b_id is None:
        return errors.season_error(
            errors.MATCH_NOT_READY, "Both teams of this match are not known yet."
        )
    return None


def _closed() -> APIException:
    return errors.season_error(
        errors.MATCH_CLOSED, "This match is not open for that action."
    )


def _not_captain() -> APIException:
    return errors.season_denied(
        errors.NOT_CAPTAIN, "Only a captain of the other team can do this."
    )


def report_denial(
    viewer: MatchViewer, match: SeasonMatch, season: Season, now: datetime
) -> APIException | None:
    if not viewer.authenticated:
        return NotAuthenticated()
    if not viewer.is_party_captain(match):
        return errors.season_denied(
            errors.NOT_CAPTAIN, "Only a captain of either team can report."
        )
    error = _season_error(season) or _ready_error(match)
    if error is not None:
        return error
    if match.status != MatchStatus.SCHEDULED:
        return _closed()
    if match.scheduled_at is None:
        return errors.season_error(
            errors.NOT_SCHEDULED, "This match has no scheduled time yet."
        )
    if now < match.scheduled_at:
        return errors.season_error(
            errors.TOO_EARLY, "A result can be reported once the match time arrives."
        )
    return None


def respond_denial(
    viewer: MatchViewer, match: SeasonMatch, season: Season
) -> APIException | None:
    if not viewer.authenticated:
        return NotAuthenticated()
    if not viewer.is_party_captain(match):
        return _not_captain()
    error = _season_error(season) or _ready_error(match)
    if error is not None:
        return error
    if match.status != MatchStatus.REPORTED:
        return _closed()
    party = {match.team_a_id, match.team_b_id} & viewer.captain_team_ids
    if not party - {match.reported_by_team_id}:
        return _not_captain()
    if match.report_response:
        return errors.season_error(
            errors.ALREADY_RESPONDED, "This report already has a response."
        )
    return None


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


def _raise(error: APIException | None) -> None:
    if error is not None:
        raise error


def _lock(match: SeasonMatch) -> SeasonMatch:
    season = (
        Season.objects.select_for_update()
        .select_related("league")
        .get(pk=match.season_id)
    )
    locked = SeasonMatch.objects.select_for_update().get(pk=match.pk)
    locked.season = season
    return locked


def _validate(match: SeasonMatch, winners: list[int]) -> tuple[int, int, int | None]:
    assert match.team_a_id is not None and match.team_b_id is not None
    try:
        return validate_games(
            winners, match.team_a_id, match.team_b_id, match.best_of, stage=match.stage
        )
    except InvalidResult as exc:
        raise errors.season_error(errors.INVALID_RESULT, str(exc)) from exc


def _snapshot(match: SeasonMatch) -> dict[str, Any]:
    return {
        "status": match.status,
        "winner_id": match.winner_id,
        "team_a_wins": match.team_a_wins,
        "team_b_wins": match.team_b_wins,
        "forfeit_by_id": match.forfeit_by_id,
        "double_forfeit": match.double_forfeit,
        "games": list(
            SeasonGame.objects.filter(match=match).values_list("winner_id", flat=True)
        ),
        "reported_games": match.reported_games,
    }


def _write_games(match: SeasonMatch, games: list[dict[str, Any]]) -> None:
    winners = [int(g["winner_team_id"]) for g in games]
    a_wins, b_wins, winner = _validate(match, winners)
    SeasonGame.objects.filter(match=match).delete()
    SeasonGame.objects.bulk_create(
        [
            SeasonGame(
                match=match,
                number=number,
                winner_id=g["winner_team_id"],
                steam_match_id=g.get("steam_match_id"),
            )
            for number, g in enumerate(games, start=1)
        ]
    )
    match.status = MatchStatus.COMPLETED
    match.team_a_wins, match.team_b_wins = a_wins, b_wins
    match.winner_id = winner
    match.forfeit_by = None
    match.double_forfeit = False


def _double_forfeit(match: SeasonMatch) -> None:
    SeasonGame.objects.filter(match=match).delete()
    match.status = MatchStatus.FORFEIT
    match.double_forfeit = True
    match.forfeit_by = None
    match.winner = None
    match.team_a_wins = match.team_b_wins = 0


def _finish(
    match: SeasonMatch,
    actor: Actor,
    action: str,
    before: dict[str, Any],
    now: datetime,
    *,
    decided: bool = True,
    details: dict[str, Any] | None = None,
) -> SeasonMatch:
    if decided:
        match.confirmed_by = actor
        match.confirmed_at = now
    match.save(update_fields=RESULT_FIELDS)
    supersede_pending(match)
    log_season(
        match.season,
        actor,
        action,
        details={
            "match_id": match.pk,
            "before": before,
            "after": _snapshot(match),
            **(details or {}),
        },
    )
    if match.status in DECIDED_STATUSES:
        on_match_decided(match)
    log.info(
        "season_match_result",
        system="seasons",
        subsystem="results",
        season_id=match.season_id,
        match_id=match.pk,
        action=action,
        from_status=before["status"],
        to_status=match.status,
        actor_id=actor_id(actor),
    )
    return match


def on_match_decided(match: SeasonMatch) -> None:
    return None


def report(
    match: SeasonMatch,
    actor: Actor,
    games: list[ReportedGame],
    *,
    now: datetime | None = None,
) -> SeasonMatch:
    now = now or timezone.now()
    with transaction.atomic():
        m = _lock(match)
        viewer = build_match_viewer(actor, m.season)
        _raise(report_denial(viewer, m, m.season, now))
        _validate(m, [g.winner_team_id for g in games])
        before = _snapshot(m)
        team_id = next(
            t for t in (m.team_a_id, m.team_b_id) if t in viewer.captain_team_ids
        )
        m.status = MatchStatus.REPORTED
        m.reported_games = [g.model_dump() for g in games]
        m.reported_by_team_id = team_id
        m.reported_by = actor
        m.reported_at = now
        m.report_response = ""
        m.report_dispute_reason = ""
        return _finish(
            m, actor, SeasonLogAction.MATCH_REPORTED, before, now, decided=False
        )


def respond_report(
    match: SeasonMatch, actor: Actor, agree: bool, reason: str = ""
) -> SeasonMatch:
    reason = reason.strip()
    with transaction.atomic():
        m = _lock(match)
        _raise(respond_denial(build_match_viewer(actor, m.season), m, m.season))
        if not agree and not reason:
            raise errors.season_error(
                errors.REASON_REQUIRED, "Say why you dispute the report."
            )
        m.report_response = (
            ReportResponse.ACKNOWLEDGED if agree else ReportResponse.DISPUTED
        )
        m.report_dispute_reason = "" if agree else reason
        m.save(update_fields=["report_response", "report_dispute_reason"])
        log_season(
            m.season,
            actor,
            SeasonLogAction.REPORT_RESPONDED,
            details={"match_id": m.pk, "response": m.report_response},
        )
    log.info(
        "season_report_responded",
        system="seasons",
        subsystem="results",
        season_id=m.season_id,
        match_id=m.pk,
        response=m.report_response,
        actor_id=actor_id(actor),
    )
    return m


def _staff_locked(match: SeasonMatch, actor: Actor) -> tuple[SeasonMatch, MatchViewer]:
    m = _lock(match)
    viewer = build_match_viewer(actor, m.season)
    _raise(staff_denial(viewer, m))
    _raise(_season_error(m.season) or _ready_error(m))
    return m, viewer


def confirm(
    match: SeasonMatch, actor: Actor, *, now: datetime | None = None
) -> SeasonMatch:
    now = now or timezone.now()
    with transaction.atomic():
        m, _ = _staff_locked(match, actor)
        if m.status != MatchStatus.REPORTED:
            raise _closed()
        before = _snapshot(m)
        _write_games(m, list(m.reported_games or []))
        clear_report(m)
        return _finish(m, actor, SeasonLogAction.MATCH_CONFIRMED, before, now)


def reject_report(
    match: SeasonMatch, actor: Actor, *, now: datetime | None = None
) -> SeasonMatch:
    now = now or timezone.now()
    with transaction.atomic():
        m, _ = _staff_locked(match, actor)
        if m.status != MatchStatus.REPORTED:
            raise _closed()
        before = _snapshot(m)
        clear_report(m)
        withdrawn = [
            team
            for team in (m.team_a, m.team_b)
            if team is not None and team.status == TeamStatus.WITHDRAWN
        ]
        if len(withdrawn) == 2 and m.stage == MatchStage.REGULAR:
            _double_forfeit(m)
        elif withdrawn:
            apply_forfeit(m, withdrawn[0], save=False)
        else:
            m.status = MatchStatus.SCHEDULED
        return _finish(
            m,
            actor,
            SeasonLogAction.REPORT_REJECTED,
            before,
            now,
            decided=bool(withdrawn),
        )


def _check_correction(m: SeasonMatch, viewer: MatchViewer) -> None:
    if not viewer.admin:
        raise PermissionDenied()
    if m.stage == MatchStage.REGULAR:
        if m.season.status != SeasonStatus.REGULAR_SEASON:
            raise errors.season_error(
                errors.BRACKET_LOCKED,
                "Regular-season results are final once playoffs begin.",
            )
        return
    following = m.next_match
    if following is not None and following.status != MatchStatus.SCHEDULED:
        raise errors.season_error(
            errors.BRACKET_LOCKED, "The next playoff match is already under way."
        )


def enter_result(
    match: SeasonMatch,
    actor: Actor,
    data: ResultRequest,
    *,
    now: datetime | None = None,
) -> SeasonMatch:
    now = now or timezone.now()
    with transaction.atomic():
        m, viewer = _staff_locked(match, actor)
        correction = m.status in DECIDED_STATUSES
        if correction:
            _check_correction(m, viewer)
        elif m.status not in OPEN_STATUSES:
            raise _closed()
        before = _snapshot(m)
        if data.games:
            _write_games(m, [g.model_dump() for g in data.games])
        elif data.forfeit_by is not None:
            team = next(
                (t for t in (m.team_a, m.team_b) if t and t.pk == data.forfeit_by),
                None,
            )
            if team is None:
                raise errors.season_error(
                    errors.INVALID_RESULT, "The forfeiting team must play this match."
                )
            SeasonGame.objects.filter(match=m).delete()
            apply_forfeit(m, team, save=False)
        else:
            if m.stage != MatchStage.REGULAR:
                raise errors.season_error(
                    errors.INVALID_RESULT, "Playoff matches cannot be double forfeits."
                )
            _double_forfeit(m)
        clear_report(m)
        action = (
            SeasonLogAction.MATCH_CORRECTED
            if correction
            else SeasonLogAction.MATCH_RESULT
        )
        return _finish(m, actor, action, before, now)


def cancel_match(
    match: SeasonMatch,
    actor: Actor,
    reason: str,
    *,
    now: datetime | None = None,
) -> SeasonMatch:
    now = now or timezone.now()
    with transaction.atomic():
        m = _lock(match)
        viewer = build_match_viewer(actor, m.season)
        if not viewer.authenticated:
            raise NotAuthenticated()
        if not viewer.admin:
            raise PermissionDenied()
        _raise(_season_error(m.season) or _ready_error(m))
        if m.stage != MatchStage.REGULAR:
            raise errors.season_error(
                errors.BRACKET_LOCKED, "Playoff matches are forfeited, not cancelled."
            )
        if m.status not in OPEN_STATUSES:
            raise _closed()
        before = _snapshot(m)
        clear_report(m)
        m.status = MatchStatus.CANCELLED
        return _finish(
            m,
            actor,
            SeasonLogAction.MATCH_CANCELLED,
            before,
            now,
            decided=False,
            details={"reason": reason},
        )
