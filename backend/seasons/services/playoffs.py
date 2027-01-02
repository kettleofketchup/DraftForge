from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from seasons import errors
from seasons.engine.bracket import bracket_positions, bracket_rounds
from seasons.engine.slots import default_slot
from seasons.log_actions import SeasonLogAction
from seasons.models import Division, Season, SeasonMatch, SeasonTeam
from seasons.models.choices import (
    MatchStage,
    MatchStatus,
    NextSlot,
    SeasonStatus,
    TeamStatus,
)
from seasons.notices.emit import NoticeItem, emit_many
from seasons.notices.reminders import catch_up_items
from seasons.notices.schemas import NoticeFacts
from seasons.services.audit import Actor, actor_id, log_season
from seasons.services.forfeits import apply_forfeit
from seasons.services.reschedule import supersede_pending
from seasons.services.rounds import last_regular_round
from seasons.services.schedule import divisions_with_teams, late_round_slot
from seasons.services.standings import division_standings
from telemetry.logging import get_logger

log = get_logger(__name__)

DECIDED: frozenset[str] = frozenset({MatchStatus.COMPLETED, MatchStatus.FORFEIT})


def _unbuildable() -> ValidationError:
    return errors.season_error(
        errors.PLAYOFFS_UNBUILDABLE,
        "Not enough active teams in a single division for the playoff bracket; "
        "lower the playoff size.",
    )


def playoff_matches(season: Season) -> list[SeasonMatch]:
    return list(
        SeasonMatch.objects.filter(season=season, stage=MatchStage.PLAYOFF).order_by(
            "round", "position"
        )
    )


def seed_teams(season: Season, now: datetime) -> list[int]:
    divisions = divisions_with_teams(season)
    if len(divisions) != 1:
        raise _unbuildable()
    division = divisions[0][0]
    rows = division_standings(
        season,
        division,
        now,
        current_round=last_regular_round(season, division.pk),
    )
    seeds = [row.team_id for row in rows if not row.withdrawn]
    if len(seeds) < season.playoff_size:
        raise _unbuildable()
    return seeds[: season.playoff_size]


def generate_playoffs(
    season: Season, actor: Actor, *, now: datetime | None = None
) -> list[SeasonMatch]:
    now = now or timezone.now()
    if SeasonMatch.objects.filter(season=season, stage=MatchStage.PLAYOFF).exists():
        raise errors.season_error(
            errors.ALREADY_GENERATED, "The playoff bracket already exists."
        )
    size = season.playoff_size
    if size <= 0:
        raise errors.season_error(errors.BAD_TRANSITION, "This season has no playoffs.")
    seeds = seed_teams(season, now)
    division = divisions_with_teams(season)[0][0]
    last = last_regular_round(season, division.pk)
    base = late_round_slot(season, last + 1, now)
    total = bracket_rounds(size)
    positions = bracket_positions(size)
    by_round: dict[int, list[SeasonMatch]] = {}
    try:
        with transaction.atomic():
            for round_n in range(total, 0, -1):
                slot = default_slot(
                    base,
                    round_n,
                    season.match_weekday,
                    season.match_time,
                    season.timezone,
                )
                created: list[SeasonMatch] = []
                for position in range(1, (size >> round_n) + 1):
                    following = (
                        by_round[round_n + 1][(position - 1) // 2]
                        if round_n < total
                        else None
                    )
                    team_a = team_b = None
                    if round_n == 1:
                        high, low = positions[position - 1]
                        team_a, team_b = seeds[high - 1], seeds[low - 1]
                    created.append(
                        SeasonMatch.objects.create(
                            season=season,
                            division=division,
                            stage=MatchStage.PLAYOFF,
                            round=round_n,
                            position=position,
                            team_a_id=team_a,
                            team_b_id=team_b,
                            best_of=season.playoff_best_of,
                            default_slot_at=slot,
                            scheduled_at=slot,
                            next_match=following,
                            next_slot=None
                            if following is None
                            else (NextSlot.A if position % 2 else NextSlot.B),
                        )
                    )
                by_round[round_n] = created
    except IntegrityError as exc:
        raise errors.season_error(
            errors.ALREADY_GENERATED, "The playoff bracket already exists."
        ) from exc
    matches = [m for r in sorted(by_round) for m in by_round[r]]
    log_season(
        season,
        actor,
        SeasonLogAction.PLAYOFFS_GENERATED,
        details={"seeds": seeds, "match_ids": [m.pk for m in matches]},
    )
    log.info(
        "season_playoffs_generated",
        system="seasons",
        subsystem="playoffs",
        season_id=season.pk,
        size=size,
        matches=len(matches),
        actor_id=actor_id(actor),
    )
    posted = NoticeItem(
        key="season.bracket_posted", unique=str(season.pk), facts=NoticeFacts()
    )
    emit_many(season, [posted, *catch_up_items(season, matches, now)])
    return matches


def retry_generate(
    season: Season, actor: Actor, *, now: datetime | None = None
) -> list[SeasonMatch]:
    with transaction.atomic():
        locked = Season.objects.select_for_update().get(pk=season.pk)
        if locked.status != SeasonStatus.PLAYOFFS:
            raise errors.season_error(
                errors.BAD_TRANSITION,
                "Playoffs are generated when the regular season ends.",
            )
        return generate_playoffs(locked, actor, now=now)


def playoff_seeds(season_id: int) -> dict[int, int]:
    first = list(
        SeasonMatch.objects.filter(
            season_id=season_id, stage=MatchStage.PLAYOFF, round=1
        )
    )
    if not first:
        return {}
    positions = bracket_positions(len(first) * 2)
    seeds: dict[int, int] = {}
    for match in first:
        high, low = positions[match.position - 1]
        if match.team_a_id is not None:
            seeds[match.team_a_id] = high
        if match.team_b_id is not None:
            seeds[match.team_b_id] = low
    return seeds


def lower_seed(match: SeasonMatch) -> SeasonTeam:
    assert match.team_a is not None and match.team_b is not None
    seeds = playoff_seeds(match.season_id)
    a = seeds.get(match.team_a_id or 0, 0)
    b = seeds.get(match.team_b_id or 0, 0)
    return match.team_b if b > a else match.team_a


def resolve_withdrawn(match: SeasonMatch, now: datetime) -> None:
    m = (
        SeasonMatch.objects.select_for_update()
        .select_related("team_a", "team_b")
        .get(pk=match.pk)
    )
    if m.stage != MatchStage.PLAYOFF or m.status != MatchStatus.SCHEDULED:
        return
    if m.team_a is None or m.team_b is None:
        return
    withdrawn = [t for t in (m.team_a, m.team_b) if t.status == TeamStatus.WITHDRAWN]
    if not withdrawn:
        return
    loser = withdrawn[0] if len(withdrawn) == 1 else lower_seed(m)
    apply_forfeit(m, loser)
    supersede_pending(m)
    log_season(
        m.season,
        None,
        SeasonLogAction.MATCH_RESULT,
        team=loser,
        details={
            "match_id": m.pk,
            "reason": "withdrawn_forfeit",
            "forfeit_by_id": loser.pk,
            "winner_id": m.winner_id,
        },
    )
    log.info(
        "season_playoff_withdrawn_forfeit",
        system="seasons",
        subsystem="playoffs",
        season_id=m.season_id,
        match_id=m.pk,
        forfeit_by_id=loser.pk,
        both_withdrawn=len(withdrawn) == 2,
    )
    advance(m, now)


def advance(match: SeasonMatch, now: datetime) -> None:
    if match.stage != MatchStage.PLAYOFF or match.status not in DECIDED:
        return
    if match.next_match_id is None or match.winner_id is None:
        return
    following = SeasonMatch.objects.select_for_update().get(pk=match.next_match_id)
    if following.status != MatchStatus.SCHEDULED:
        log.warning(
            "season_playoff_advance_skipped",
            system="seasons",
            subsystem="playoffs",
            season_id=match.season_id,
            match_id=match.pk,
            next_match_id=following.pk,
            next_status=following.status,
        )
        return
    field = "team_a" if match.next_slot == NextSlot.A else "team_b"
    paired = getattr(following, f"{field}_id") != match.winner_id
    if paired:
        setattr(following, f"{field}_id", match.winner_id)
        following.save(update_fields=[field])
        supersede_pending(following)
        log.info(
            "season_playoff_advanced",
            system="seasons",
            subsystem="playoffs",
            season_id=match.season_id,
            match_id=match.pk,
            next_match_id=following.pk,
            slot=match.next_slot,
            team_id=match.winner_id,
        )
    resolve_withdrawn(following, now)
    if paired:
        following.refresh_from_db()
        emit_many(match.season, catch_up_items(match.season, [following], now))


def resolve_team_matches(team: SeasonTeam, now: datetime) -> list[int]:
    ids = list(
        SeasonMatch.objects.filter(
            season_id=team.season_id,
            stage=MatchStage.PLAYOFF,
            status=MatchStatus.SCHEDULED,
        )
        .filter(team_a__isnull=False, team_b__isnull=False)
        .filter(Q(team_a=team) | Q(team_b=team))
        .values_list("pk", flat=True)
    )
    for pk in ids:
        resolve_withdrawn(SeasonMatch(pk=pk), now)
    return ids


def final_match(season: Season) -> SeasonMatch | None:
    return (
        SeasonMatch.objects.filter(
            season=season, stage=MatchStage.PLAYOFF, next_match__isnull=True
        )
        .select_related("winner")
        .order_by("-round")
        .first()
    )


def check_final_decided(season: Season) -> None:
    final = final_match(season)
    if final is None or final.status not in DECIDED or final.winner_id is None:
        raise errors.season_error(
            errors.MATCHES_OPEN, "The playoff final must be decided first."
        )


def season_champions(
    season: Season, now: datetime
) -> list[tuple[Division | None, SeasonTeam]]:
    """The season's champion, or without a final each division's winner.

    The division is None when the team won the whole season.
    """
    if season.status != SeasonStatus.COMPLETED:
        return []
    if final_match(season) is None:
        divisions = season.divisions.order_by("order", "pk")
        tables = [(d, division_standings(season, d, now)) for d in divisions]
        tables = [(division, rows) for division, rows in tables if rows]
        if len(tables) > 1:
            return [
                (division, SeasonTeam.objects.get(pk=rows[0].team_id))
                for division, rows in tables
                if not rows[0].withdrawn
            ]
    champion = season_champion(season, now)
    return [] if champion is None else [(None, champion)]


def season_champion(season: Season, now: datetime | None = None) -> SeasonTeam | None:
    if season.status != SeasonStatus.COMPLETED:
        return None
    final = final_match(season)
    if final is not None:
        return final.winner
    now = now or timezone.now()
    for division in season.divisions.order_by("order", "pk"):
        rows = division_standings(season, division, now)
        if rows:
            return SeasonTeam.objects.get(pk=rows[0].team_id)
    return None
