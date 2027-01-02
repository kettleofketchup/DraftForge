from datetime import datetime
from typing import Any
from zoneinfo import available_timezones

import nh3
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from league.models import League
from seasons import errors, types
from seasons.api_schemas import (
    DivisionCreate,
    DivisionUpdate,
    SeasonConfigIn,
    SeasonCreate,
    SeasonUpdate,
)
from seasons.engine.swiss import swiss_round_limit
from seasons.log_actions import SeasonLogAction
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    Season,
    SeasonMatch,
    SeasonTeam,
    SeasonTemplate,
)
from seasons.models.choices import (
    MatchStage,
    MatchStatus,
    SeasonFormat,
    SeasonStatus,
    TeamStatus,
)
from seasons.models.config import SeasonConfigFields
from seasons.notices.emit import NoticeItem, emit_many, stamp
from seasons.notices.schemas import NoticeFacts
from seasons.services import playoffs, schedule
from seasons.services.audit import Actor, actor_id, log_season
from seasons.services.reschedule import supersede_pending_for
from telemetry.logging import get_logger

log = get_logger(__name__)

DEFAULT_DIVISION_NAME = "Main"
DIVISION_CAP_FIELDS: frozenset[str] = frozenset(
    {"team_mmr_total_cap", "player_mmr_cap"}
)
ALWAYS_EDITABLE: frozenset[str] = frozenset(
    {
        "name",
        "description",
        "registration_opens_at",
        "registration_closes_at",
        "roster_lock_at",
        "season_starts_at",
    }
)
DATE_ORDER: tuple[str, ...] = (
    "registration_opens_at",
    "registration_closes_at",
    "roster_lock_at",
    "season_starts_at",
)
DELETABLE_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.DRAFT, SeasonStatus.CANCELLED}
)
DIVISION_EDITABLE_STATUSES: frozenset[str] = frozenset(
    {
        SeasonStatus.DRAFT,
        SeasonStatus.REGISTRATION_OPEN,
        SeasonStatus.REGISTRATION_CLOSED,
    }
)
DIVISION_CAP_EDITABLE_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.DRAFT, SeasonStatus.REGISTRATION_OPEN}
)

ALLOWED: dict[str, set[str]] = {
    SeasonStatus.DRAFT: {SeasonStatus.REGISTRATION_OPEN},
    SeasonStatus.REGISTRATION_OPEN: {
        SeasonStatus.REGISTRATION_CLOSED,
        SeasonStatus.CANCELLED,
    },
    SeasonStatus.REGISTRATION_CLOSED: {
        SeasonStatus.REGISTRATION_OPEN,
        SeasonStatus.REGULAR_SEASON,
        SeasonStatus.CANCELLED,
    },
    SeasonStatus.REGULAR_SEASON: {
        SeasonStatus.PLAYOFFS,
        SeasonStatus.COMPLETED,
        SeasonStatus.CANCELLED,
    },
    SeasonStatus.PLAYOFFS: {SeasonStatus.COMPLETED, SeasonStatus.CANCELLED},
}
PLAYOFF_SIZE_LOWERING_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.REGISTRATION_CLOSED, SeasonStatus.REGULAR_SEASON}
)
STARTED_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.REGULAR_SEASON, SeasonStatus.PLAYOFFS}
)
OPEN_MATCH_STATUSES: tuple[str, ...] = (MatchStatus.SCHEDULED, MatchStatus.REPORTED)
SWISS_DIVISION_MAX = 32


def default_tiebreakers(format: str) -> list[str]:
    if format == SeasonFormat.SWISS:
        return list(types.DEFAULT_TIEBREAKERS_SWISS)
    return list(types.DEFAULT_TIEBREAKERS_ROUND_ROBIN)


def league_timezone(league: League) -> str:
    if league.timezone in available_timezones():
        return league.timezone
    log.warning(
        "season_league_timezone_invalid",
        system="seasons",
        subsystem="lifecycle",
        league_id=league.pk,
    )
    return "UTC"


def config_values(source: SeasonConfigFields | SeasonConfigIn) -> dict[str, Any]:
    return {field: getattr(source, field) for field in SeasonConfigIn.model_fields}


def fill_config_defaults(obj: SeasonConfigFields, league: League) -> None:
    obj.tiebreakers = list(obj.tiebreakers or default_tiebreakers(obj.format))
    obj.timezone = obj.timezone or league_timezone(league)


def validate_config(obj: SeasonConfigFields) -> None:
    if obj.roster_min > obj.roster_max:
        raise errors.season_error(
            errors.INVALID_ROSTER_SIZE,
            "Minimum roster size cannot exceed the maximum.",
        )
    if obj.format == SeasonFormat.SWISS and not obj.swiss_rounds:
        raise errors.season_error(
            errors.SWISS_ROUNDS_REQUIRED, "Swiss seasons need a number of rounds."
        )
    if obj.timezone not in available_timezones():
        raise errors.season_error(errors.INVALID_TIMEZONE, "Unknown timezone.")


def validate_dates(season: Season) -> None:
    dates: list[datetime] = [
        value
        for value in (getattr(season, field) for field in DATE_ORDER)
        if value is not None
    ]
    if dates != sorted(dates):
        raise errors.season_error(
            errors.INVALID_DATES,
            "Dates must run registration opens, registration closes, roster lock, "
            "season start.",
        )


def _load_template(league: League, template_id: int | None) -> SeasonTemplate | None:
    if template_id is None:
        return None
    template = SeasonTemplate.objects.filter(league=league, pk=template_id).first()
    if template is None:
        raise errors.season_error(
            errors.UNKNOWN_TEMPLATE, "That template does not exist in this league."
        )
    return template


def _create_config(
    data: SeasonCreate, template: SeasonTemplate | None
) -> dict[str, Any]:
    requested = config_values(data)
    if template is None:
        return requested
    sent = data.model_fields_set
    values = config_values(template) | {
        field: value for field, value in requested.items() if field in sent
    }
    if values["format"] != template.format and "tiebreakers" not in sent:
        values["tiebreakers"] = None
    values["notifications"] = template.notifications
    return values


def create_season(league: League, actor: Actor, data: SeasonCreate) -> Season:
    with transaction.atomic():
        LeagueSeasonSettings.objects.select_for_update().get_or_create(league=league)
        template = _load_template(league, data.template_id)
        top = Season.objects.filter(league=league).aggregate(top=Max("number"))["top"]
        number = (top or 0) + 1
        season = Season(
            league=league,
            number=number,
            created_by=actor,
            name=data.name or f"Season {number}",
            description=nh3.clean(data.description),
            **{field: getattr(data, field) for field in DATE_ORDER},
            **_create_config(data, template),
        )
        fill_config_defaults(season, league)
        validate_config(season)
        validate_dates(season)
        season.save()
        Division.objects.create(
            season=season, name=DEFAULT_DIVISION_NAME, order=0, is_default=True
        )
        log_season(
            season,
            actor,
            SeasonLogAction.SEASON_CREATED,
            details=(
                {"template_id": template.pk, "template_name": template.name}
                if template
                else None
            ),
        )
    log.info(
        "season_created",
        system="seasons",
        subsystem="lifecycle",
        season_id=season.pk,
        league_id=league.pk,
        number=number,
        actor_id=actor_id(actor),
    )
    return season


def _check_freeze(season: Season, changes: dict[str, Any]) -> None:
    config = set(changes) - ALWAYS_EDITABLE
    if not config or season.status == SeasonStatus.DRAFT:
        return
    if season.status == SeasonStatus.REGISTRATION_OPEN:
        if (
            "format" in config
            and season.teams.filter(status=TeamStatus.APPROVED).exists()
        ):
            raise errors.season_error(
                errors.SEASON_FROZEN,
                "The format is locked once a team has been approved.",
            )
        return
    if (
        season.status in PLAYOFF_SIZE_LOWERING_STATUSES
        and config == {"playoff_size"}
        and changes["playoff_size"] < season.playoff_size
    ):
        return
    raise errors.season_error(
        errors.SEASON_FROZEN,
        "Only the name, description and dates can change at this stage.",
    )


def update_season(season: Season, actor: Actor, data: SeasonUpdate) -> Season:
    requested = data.model_dump(exclude_unset=True)
    if "description" in requested:
        requested["description"] = nh3.clean(requested["description"])
    with transaction.atomic():
        locked = Season.objects.select_for_update().get(pk=season.pk)
        if "name" in requested and not requested["name"]:
            requested["name"] = f"Season {locked.number}"
        changes = {
            field: value
            for field, value in requested.items()
            if getattr(locked, field) != value
        }
        _check_freeze(locked, changes)
        old_format = locked.format
        for field, value in changes.items():
            setattr(locked, field, value)
        if (
            "format" in changes
            and "tiebreakers" not in requested
            and list(locked.tiebreakers) == default_tiebreakers(old_format)
        ):
            locked.tiebreakers = default_tiebreakers(locked.format)
        validate_config(locked)
        validate_dates(locked)
        if changes:
            locked.save()
            log_season(
                locked,
                actor,
                SeasonLogAction.SEASON_UPDATED,
                details={"fields": sorted(changes)},
            )
    if changes:
        log.info(
            "season_updated",
            system="seasons",
            subsystem="lifecycle",
            season_id=locked.pk,
            fields=sorted(changes),
            actor_id=actor_id(actor),
        )
    return locked


def delete_season(season: Season, actor: Actor) -> None:
    with transaction.atomic():
        locked = Season.objects.select_for_update().get(pk=season.pk)
        if locked.status not in DELETABLE_STATUSES:
            raise errors.season_error(
                errors.SEASON_NOT_DELETABLE,
                "Only draft or cancelled seasons can be deleted; cancel it first.",
            )
        season_id, league_id, status = locked.pk, locked.league_id, locked.status
        locked.delete()
    log.info(
        "season_deleted",
        system="seasons",
        subsystem="lifecycle",
        season_id=season_id,
        league_id=league_id,
        status=status,
        actor_id=actor_id(actor),
    )


def _check_transition(season: Season, to: str, now: datetime) -> None:
    if season.status == SeasonStatus.DRAFT and to == SeasonStatus.CANCELLED:
        raise errors.season_error(
            errors.BAD_TRANSITION, "Delete the draft instead of cancelling it."
        )
    if to not in ALLOWED.get(season.status, set()):
        raise errors.season_error(
            errors.BAD_TRANSITION,
            f"A season cannot move from {season.status} to {to}.",
        )
    if to == SeasonStatus.REGISTRATION_OPEN:
        if season.status == SeasonStatus.DRAFT:
            validate_config(season)
            validate_dates(season)
        elif SeasonMatch.objects.filter(season=season).exists():
            raise errors.season_error(
                errors.BAD_TRANSITION,
                "Registration cannot reopen once matches exist.",
            )
    if to == SeasonStatus.REGULAR_SEASON:
        _check_start(season)
    if to == SeasonStatus.COMPLETED and season.status == SeasonStatus.REGULAR_SEASON:
        if season.playoff_size > 0:
            raise errors.season_error(
                errors.BAD_TRANSITION,
                "This season has playoffs; move it to playoffs instead.",
            )
        _check_regular_done(season, now)
    if to == SeasonStatus.PLAYOFFS:
        if season.playoff_size <= 0:
            raise errors.season_error(
                errors.BAD_TRANSITION,
                "This season has no playoffs; complete it instead.",
            )
        _check_regular_done(season, now)
    if to == SeasonStatus.COMPLETED and season.status == SeasonStatus.PLAYOFFS:
        playoffs.check_final_decided(season)


def _check_regular_done(season: Season, now: datetime) -> None:
    if SeasonMatch.objects.filter(
        season=season, stage=MatchStage.REGULAR, status__in=OPEN_MATCH_STATUSES
    ).exists():
        raise errors.season_error(
            errors.MATCHES_OPEN, "Every regular-season match must be finished first."
        )
    if season.format != SeasonFormat.SWISS:
        return
    for division, _ in schedule.divisions_with_teams(season):
        if schedule.division_current_round(season, division, now) < (
            season.swiss_rounds or 0
        ):
            raise errors.season_error(
                errors.ROUNDS_REMAINING, "Every Swiss round must be played first."
            )


def _check_start(season: Season) -> None:
    if season.season_starts_at is None:
        raise errors.season_error(
            errors.START_DATE_REQUIRED, "Set the season start date first."
        )
    if season.teams.filter(status=TeamStatus.PENDING).exists():
        raise errors.season_error(
            errors.TEAMS_PENDING, "Approve or reject every pending team first."
        )
    divisions = schedule.divisions_with_teams(season)
    if not divisions or any(len(teams) < 2 for _, teams in divisions):
        raise errors.season_error(
            errors.NOT_ENOUGH_TEAMS,
            "Every division with teams needs at least two approved teams.",
        )
    approved = [team.pk for _, teams in divisions for team in teams]
    sizes = dict(
        SeasonTeam.objects.filter(pk__in=approved)
        .annotate(size=Count("members", filter=Q(members__active=True)))
        .values_list("pk", "size")
    )
    if any(
        not season.roster_min <= sizes.get(pk, 0) <= season.roster_max
        for pk in approved
    ):
        raise errors.season_error(
            errors.ROSTER_SIZE,
            "Every approved team needs a roster within the season's size limits.",
        )
    if season.format == SeasonFormat.SWISS:
        rounds = season.swiss_rounds or 0
        for _, teams in divisions:
            n = len(teams)
            if n > SWISS_DIVISION_MAX or rounds > swiss_round_limit(n):
                raise errors.season_error(
                    errors.SWISS_ROUNDS_TOO_MANY,
                    "A division has too many teams, or too few for the Swiss rounds.",
                )
    if season.playoff_size > 0 and (
        len(divisions) != 1 or len(divisions[0][1]) < season.playoff_size
    ):
        raise errors.season_error(
            errors.PLAYOFFS_UNBUILDABLE,
            "Playoffs need exactly one division with teams, holding at least as "
            "many approved teams as the bracket.",
        )


def _cancel_matches(season: Season, previous: str, now: datetime) -> dict[str, int]:
    currents: dict[int, int] = {}
    if previous == SeasonStatus.REGULAR_SEASON:
        currents = {
            division.pk: schedule.division_current_round(season, division, now)
            for division in season.divisions.all()
        }
    open_matches = SeasonMatch.objects.filter(
        season=season, status__in=OPEN_MATCH_STATUSES
    )
    supersede_pending_for(open_matches.values_list("pk", flat=True))
    cancelled = open_matches.update(
        status=MatchStatus.CANCELLED,
        reported_games=None,
        reported_by_team=None,
        report_response="",
        report_dispute_reason="",
    )
    unopened = 0
    for division_id, current in currents.items():
        unopened += (
            SeasonMatch.objects.filter(
                division_id=division_id, stage=MatchStage.REGULAR, round__gt=current
            )
            .filter(
                Q(team_b__isnull=True, status=MatchStatus.COMPLETED)
                | Q(
                    status=MatchStatus.FORFEIT,
                    forfeit_by__status=TeamStatus.WITHDRAWN,
                )
            )
            .update(status=MatchStatus.CANCELLED)
        )
    return {"cancelled_open": cancelled, "cancelled_unopened": unopened}


def _news(season: Season, previous: str, now: datetime) -> list[NoticeItem]:
    """``season`` already has its new status."""
    if season.status == SeasonStatus.REGISTRATION_OPEN:
        return [
            NoticeItem(
                key="season.registration_open",
                unique=f"{season.pk}:{stamp(now)}",
                facts=NoticeFacts(reopened=previous != SeasonStatus.DRAFT),
            )
        ]
    return [
        NoticeItem(
            key="season.champion_posted",
            unique=f"{season.pk}:{division.pk}" if division else str(season.pk),
            facts=NoticeFacts(
                champion_id=champion.pk, division_id=division.pk if division else None
            ),
        )
        for division, champion in playoffs.season_champions(season, now)
    ]


def transition(
    season: Season, to: str, actor: Actor, *, now: datetime | None = None
) -> Season:
    now = now or timezone.now()
    with transaction.atomic():
        locked = Season.objects.select_for_update().get(pk=season.pk)
        previous = locked.status
        _check_transition(locked, to, now)
        details: dict[str, Any] = {"from": previous, "to": to, "at": now.isoformat()}
        if to == SeasonStatus.REGULAR_SEASON:
            scheduled = schedule.generate_regular_schedule(locked, actor, now=now)
            details["matches"] = len(scheduled)
        elif to == SeasonStatus.PLAYOFFS:
            created = playoffs.generate_playoffs(locked, actor, now=now)
            details["playoff_matches"] = len(created)
        elif to == SeasonStatus.CANCELLED and previous in STARTED_STATUSES:
            details.update(_cancel_matches(locked, previous, now))
        locked.status = to
        locked.save(update_fields=["status", "updated_at"])
        log_season(locked, actor, SeasonLogAction.SEASON_TRANSITION, details=details)
        emit_many(locked, _news(locked, previous, now))
    log.info(
        "season_transition",
        system="seasons",
        subsystem="lifecycle",
        season_id=locked.pk,
        from_status=previous,
        to_status=to,
        actor_id=actor_id(actor),
    )
    return locked


def _check_division_status(season: Season) -> None:
    if season.status not in DIVISION_EDITABLE_STATUSES:
        raise errors.season_error(
            errors.SEASON_FROZEN, "Divisions are fixed once the season has started."
        )


def _name_taken() -> ValidationError:
    return errors.season_error(
        errors.DIVISION_NAME_TAKEN, "A division with that name already exists."
    )


def create_division(season: Season, actor: Actor, data: DivisionCreate) -> Division:
    _check_division_status(season)
    order = data.order
    if order is None:
        top = season.divisions.aggregate(top=Max("order"))["top"]
        order = (top or 0) + 1
    try:
        with transaction.atomic():
            division = Division.objects.create(
                season=season,
                name=data.name,
                order=order,
                team_mmr_total_cap=data.team_mmr_total_cap,
                player_mmr_cap=data.player_mmr_cap,
            )
            log_season(
                season,
                actor,
                SeasonLogAction.DIVISION_CREATED,
                details={"division_id": division.pk, "name": division.name},
            )
    except IntegrityError as exc:
        raise _name_taken() from exc
    return division


def update_division(division: Division, actor: Actor, data: DivisionUpdate) -> Division:
    requested = data.model_dump(exclude_unset=True)
    changes = {k: v for k, v in requested.items() if getattr(division, k) != v}
    if changes.keys() & DIVISION_CAP_FIELDS and (
        division.season.status not in DIVISION_CAP_EDITABLE_STATUSES
    ):
        raise errors.season_error(
            errors.SEASON_FROZEN, "Division caps are fixed once registration closes."
        )
    if not changes:
        return division
    for field, value in changes.items():
        setattr(division, field, value)
    try:
        with transaction.atomic():
            division.save(update_fields=list(changes))
            log_season(
                division.season,
                actor,
                SeasonLogAction.DIVISION_UPDATED,
                details={"division_id": division.pk, "fields": sorted(changes)},
            )
    except IntegrityError as exc:
        raise _name_taken() from exc
    return division


def delete_division(division: Division, actor: Actor) -> None:
    season = division.season
    if division.is_default:
        raise errors.season_error(
            errors.DEFAULT_DIVISION, "The default division cannot be deleted."
        )
    if SeasonMatch.objects.filter(division=division).exists():
        raise errors.season_error(
            errors.DIVISION_NOT_EMPTY, "Matches have been played in this division."
        )
    _check_division_status(season)
    with transaction.atomic():
        teams = SeasonTeam.objects.filter(division=division)
        if (
            teams.filter(status__in=[TeamStatus.PENDING, TeamStatus.APPROVED]).exists()
            or SeasonMatch.objects.filter(division=division).exists()
        ):
            raise errors.season_error(
                errors.DIVISION_NOT_EMPTY, "Move this division's teams out first."
            )
        default = season.divisions.get(is_default=True)
        moved = list(teams.values_list("pk", flat=True))
        teams.update(division=default)
        details = {
            "division_id": division.pk,
            "name": division.name,
            "reassigned_team_ids": moved,
        }
        division.delete()
        log_season(season, actor, SeasonLogAction.DIVISION_DELETED, details=details)
