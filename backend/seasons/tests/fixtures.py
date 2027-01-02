from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta
from itertools import count
from typing import Any

from app.models import CustomUser
from common.game import GameType
from league.models import League, LeagueUser
from org.models import Organization, OrgUser, OrgUserGameMmr
from seasons.api_schemas import SeasonCreate
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    Season,
    SeasonMatch,
    SeasonNotice,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.notices.schemas import NoticeFacts, disabled_notifications
from seasons.services.lifecycle import create_season, transition

_seq = count(1)


def _next() -> int:
    return next(_seq)


def make_org_league(
    *, private: bool = False, enabled: bool = True
) -> tuple[Organization, League]:
    n = _next()
    org = Organization.objects.create(name=f"Season Org {n}", members_private=private)
    league = League.objects.create(
        organization=org, name=f"Season League {n}", timezone="UTC"
    )
    LeagueSeasonSettings.objects.create(league=league, enabled=enabled)
    return org, league


def make_org_member(
    org: Organization,
    league: League | None = None,
    *,
    mmr: int | None = None,
    league_member: bool = False,
) -> CustomUser:
    user = CustomUser.objects.create_user(
        username=f"season_user_{_next()}", password="x"
    )
    org_user = OrgUser.objects.create(user=user, organization=org)
    if mmr is not None:
        OrgUserGameMmr.objects.create(
            org_user=org_user, game_type=GameType.DOTA2, mmr=mmr
        )
    if league_member:
        if league is None:
            raise ValueError("league_member=True needs a league")
        LeagueUser.objects.create(
            user=user, org_user=org_user, league=league, mmr=mmr or 0
        )
    return user


def make_season(league: League, **overrides: Any) -> Season:
    create_fields = {
        k: v for k, v in overrides.items() if k in SeasonCreate.model_fields
    }
    extra = {"notifications": disabled_notifications()} | {
        k: v for k, v in overrides.items() if k not in create_fields
    }
    season = create_season(league, None, SeasonCreate.model_validate(create_fields))
    Season.objects.filter(pk=season.pk).update(**extra)
    season.refresh_from_db()
    return season


def make_team(
    season: Season,
    captain: CustomUser,
    members: Sequence[CustomUser] = (),
    *,
    status: str = "approved",
    division: Division | None = None,
) -> SeasonTeam:
    if division is None and status == "approved":
        division = season.divisions.get(is_default=True)
    team = SeasonTeam.objects.create(
        season=season,
        division=division,
        name=f"Team {_next()}",
        captain=captain,
        status=status,
    )
    active = status in {"pending", "approved"}
    for user in [captain, *[m for m in members if m.pk != captain.pk]]:
        SeasonTeamMember.objects.create(
            team=team,
            user=user,
            role="player",
            active=active,
            left_reason="" if active else "team_withdrawn",
        )
    return team


def make_match(
    season: Season,
    a: SeasonTeam | None,
    b: SeasonTeam | None,
    *,
    round: int = 1,
    position: int = 1,
    stage: str = "regular",
    status: str = "scheduled",
    **kw: Any,
) -> SeasonMatch:
    division = kw.pop("division", None) or (
        (a.division if a is not None else None) or season.divisions.get(is_default=True)
    )
    kw.setdefault("best_of", season.match_best_of)
    return SeasonMatch.objects.create(
        season=season,
        division=division,
        team_a=a,
        team_b=b,
        round=round,
        position=position,
        stage=stage,
        status=status,
        **kw,
    )


SCHEDULE_START = datetime(2026, 1, 4, tzinfo=UTC)


def round_slot(round_n: int) -> datetime:
    return datetime(2026, 1, 4, 19, tzinfo=UTC) + timedelta(weeks=round_n - 1)


def make_closed_season(
    org: Organization,
    league: League,
    teams: int,
    *,
    start: datetime | None = SCHEDULE_START,
    division: Division | None = None,
    **overrides: Any,
) -> tuple[Season, list[SeasonTeam]]:
    overrides.setdefault("roster_min", 1)
    season = make_season(
        league,
        season_starts_at=start,
        match_weekday=0,
        match_time=time(19, 0),
        timezone="UTC",
        **overrides,
    )
    Season.objects.filter(pk=season.pk).update(status="registration_closed")
    season.refresh_from_db()
    built = [
        make_team(season, make_org_member(org), division=division) for _ in range(teams)
    ]
    return season, built


def start_season(season: Season, now: datetime | None = None) -> Season:
    return transition(season, "regular_season", None, now=now)


def complete_round(season: Season, round_n: int) -> None:
    for match in SeasonMatch.objects.filter(
        season=season, round=round_n, status="scheduled", team_b__isnull=False
    ):
        match.status = "completed"
        match.winner_id = match.team_a_id
        match.team_a_wins = (match.best_of + 2) // 2
        match.team_b_wins = 0
        match.save()


def make_notice(
    season: Season, message_key: str, facts: NoticeFacts, *, now: datetime, **kw: Any
) -> SeasonNotice:
    kw.setdefault("expires_at", now + timedelta(hours=24))
    kw.setdefault("next_attempt_at", now)
    return SeasonNotice.objects.create(
        season=season,
        message_key=message_key,
        key=f"{message_key}:{_next()}",
        facts=facts.model_dump(mode="json", exclude_none=True),
        **kw,
    )
