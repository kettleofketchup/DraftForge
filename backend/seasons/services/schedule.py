from collections import Counter
from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from seasons import errors
from seasons.engine.round_robin import round_robin
from seasons.engine.slots import default_slot, next_weekly_slot_after
from seasons.engine.swiss import pair_next_round, pair_round_one, rematches
from seasons.engine.types import Pair
from seasons.log_actions import SeasonLogAction
from seasons.models import Division, Season, SeasonMatch, SeasonTeam
from seasons.models.choices import (
    MatchStage,
    MatchStatus,
    SeasonFormat,
    SeasonStatus,
    TeamStatus,
)
from seasons.notices.emit import NoticeItem, emit_many
from seasons.notices.reminders import catch_up_items
from seasons.notices.schemas import NoticeFacts
from seasons.services.audit import Actor, actor_id, log_season
from seasons.services.rounds import (
    division_current_round,
    season_current_round,
    total_regular_rounds,
)
from seasons.services.standings import division_standings
from telemetry.logging import get_logger

log = get_logger(__name__)

__all__ = [
    "division_current_round",
    "season_current_round",
    "total_regular_rounds",
]

DONE_STATUSES: frozenset[str] = frozenset(
    {MatchStatus.COMPLETED, MatchStatus.FORFEIT, MatchStatus.CANCELLED}
)
PLAYED_STATUSES: frozenset[str] = frozenset(
    {MatchStatus.COMPLETED, MatchStatus.FORFEIT}
)


def served_played_pairs(division: Division) -> set[frozenset[int]]:
    rows = SeasonMatch.objects.filter(
        division=division,
        stage=MatchStage.REGULAR,
        status__in=PLAYED_STATUSES,
        team_b__isnull=False,
    ).values_list("team_a_id", "team_b_id")
    return {frozenset((a, b)) for a, b in rows}


def byes_received(division: Division) -> dict[int, int]:
    rows = SeasonMatch.objects.filter(
        division=division,
        stage=MatchStage.REGULAR,
        status=MatchStatus.COMPLETED,
        team_b__isnull=True,
    ).values_list("team_a_id", flat=True)
    return dict(Counter(rows))


def approved_teams(division: Division) -> list[SeasonTeam]:
    teams = SeasonTeam.objects.filter(division=division, status=TeamStatus.APPROVED)
    return sorted(teams, key=lambda t: (t.seed is None, t.seed or 0, t.pk))


def divisions_with_teams(season: Season) -> list[tuple[Division, list[SeasonTeam]]]:
    out: list[tuple[Division, list[SeasonTeam]]] = []
    for division in season.divisions.order_by("order", "pk"):
        teams = approved_teams(division)
        if teams:
            out.append((division, teams))
    return out


def round_slot(season: Season, round_n: int) -> datetime:
    if season.season_starts_at is None:
        raise errors.season_error(
            errors.START_DATE_REQUIRED, "Set the season start date first."
        )
    return default_slot(
        season.season_starts_at,
        round_n,
        season.match_weekday,
        season.match_time,
        season.timezone,
    )


def late_round_slot(season: Season, round_n: int, now: datetime) -> datetime:
    upcoming = next_weekly_slot_after(
        now, season.match_weekday, season.match_time, season.timezone
    )
    return max(round_slot(season, round_n), upcoming)


def create_round(
    season: Season,
    division: Division,
    round_n: int,
    pairs: list[Pair],
    slot: datetime,
) -> list[SeasonMatch]:
    matches = [
        SeasonMatch(
            season=season,
            division=division,
            stage=MatchStage.REGULAR,
            round=round_n,
            position=position,
            team_a_id=pair.a,
            team_b_id=pair.b,
            best_of=season.match_best_of,
            default_slot_at=slot,
            scheduled_at=slot,
            status=MatchStatus.SCHEDULED
            if pair.b is not None
            else MatchStatus.COMPLETED,
        )
        for position, pair in enumerate(pairs, start=1)
    ]
    try:
        with transaction.atomic():
            return SeasonMatch.objects.bulk_create(matches)
    except IntegrityError as exc:
        raise errors.season_error(
            errors.ALREADY_GENERATED, "This round has already been generated."
        ) from exc


def _announce(
    season: Season, round_n: int, created: list[SeasonMatch], now: datetime
) -> None:
    posted = NoticeItem(
        key="season.round_posted",
        unique=f"{season.pk}:{round_n}",
        facts=NoticeFacts(round=round_n),
    )
    emit_many(season, [posted, *catch_up_items(season, created, now)])


def generate_regular_schedule(
    season: Season, actor: Actor, *, now: datetime | None = None
) -> list[SeasonMatch]:
    now = now or timezone.now()
    created: list[SeasonMatch] = []
    for division, teams in divisions_with_teams(season):
        if season.format == SeasonFormat.SWISS:
            pairs = pair_round_one([(t.pk, t.seed) for t in teams], season.pk)
            created += create_round(season, division, 1, pairs, round_slot(season, 1))
            continue
        rounds = round_robin(
            [t.pk for t in teams],
            double=season.format == SeasonFormat.DOUBLE_ROUND_ROBIN,
        )
        for round_n, pairs in enumerate(rounds, start=1):
            created += create_round(
                season, division, round_n, pairs, round_slot(season, round_n)
            )
    _log_generated(season, actor, created)
    _announce(season, 1, created, now)
    return created


def _log_generated(season: Season, actor: Actor, created: list[SeasonMatch]) -> None:
    rounds = sorted({m.round for m in created})
    divisions = sorted({m.division_id for m in created})
    log_season(
        season,
        actor,
        SeasonLogAction.SCHEDULE_GENERATED,
        details={"rounds": rounds, "division_ids": divisions, "matches": len(created)},
    )
    log.info(
        "season_schedule_generated",
        system="seasons",
        subsystem="schedule",
        season_id=season.pk,
        rounds=rounds,
        division_ids=divisions,
        matches=len(created),
        actor_id=actor_id(actor),
    )


def _next_swiss_round(
    season: Season,
    actor: Actor,
    now: datetime,
    expected_round: int | None,
) -> list[SeasonMatch]:
    active = divisions_with_teams(season)
    if not active:
        raise errors.season_error(
            errors.SCHEDULE_COMPLETE, "No division has an active team left."
        )
    current = {d.pk: division_current_round(season, d, now) for d, _ in active}
    target = max(current.values()) + 1
    if expected_round is not None and expected_round < target:
        raise errors.season_error(
            errors.ALREADY_GENERATED, f"Round {expected_round} already exists."
        )
    assert season.swiss_rounds is not None
    if target > season.swiss_rounds:
        raise errors.season_error(
            errors.SCHEDULE_COMPLETE, "Every Swiss round has been generated."
        )
    if expected_round is not None and expected_round > target:
        raise errors.season_error(
            errors.ROUND_INCOMPLETE, f"Round {target} is the next round."
        )
    if (
        SeasonMatch.objects.filter(
            division__in=[d for d, _ in active],
            stage=MatchStage.REGULAR,
            round=target - 1,
        )
        .exclude(status__in=DONE_STATUSES)
        .exists()
    ):
        raise errors.season_error(
            errors.ROUND_INCOMPLETE,
            f"Every round {target - 1} match must be finished first.",
        )
    slot = late_round_slot(season, target, now)
    created: list[SeasonMatch] = []
    for division, _ in active:
        rows = division_standings(
            season, division, now, current_round=current[division.pk]
        )
        played = served_played_pairs(division)
        pairs = pair_next_round(rows, played, byes_received(division))
        repeats = rematches(pairs, played)
        if repeats:
            log.warning(
                "season_swiss_rematches",
                system="seasons",
                subsystem="schedule",
                season_id=season.pk,
                division_id=division.pk,
                round=target,
                rematches=repeats,
            )
        created += create_round(season, division, target, pairs, slot)
    _log_generated(season, actor, created)
    _announce(season, target, created, now)
    return created


def _lock_regular_season(season: Season) -> Season:
    locked = Season.objects.select_for_update().get(pk=season.pk)
    if locked.status != SeasonStatus.REGULAR_SEASON:
        raise errors.season_error(
            errors.NOT_REGULAR_SEASON,
            "The schedule can only be generated during the regular season.",
        )
    return locked


def generate_next_swiss_round(
    season: Season,
    actor: Actor,
    *,
    now: datetime | None = None,
    expected_round: int | None = None,
) -> list[SeasonMatch]:
    now = now or timezone.now()
    with transaction.atomic():
        locked = _lock_regular_season(season)
        return _next_swiss_round(locked, actor, now, expected_round)


def generate(
    season: Season,
    actor: Actor,
    *,
    now: datetime | None = None,
    expected_round: int | None = None,
) -> list[SeasonMatch]:
    if season.format == SeasonFormat.SWISS:
        return generate_next_swiss_round(
            season, actor, now=now, expected_round=expected_round
        )
    with transaction.atomic():
        locked = _lock_regular_season(season)
        if SeasonMatch.objects.filter(season=locked, stage=MatchStage.REGULAR).exists():
            raise errors.season_error(
                errors.ALREADY_GENERATED,
                "The round-robin schedule has already been generated.",
            )
        return generate_regular_schedule(locked, actor, now=now)
