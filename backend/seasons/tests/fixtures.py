from collections.abc import Sequence
from itertools import count
from typing import Any

from app.models import CustomUser
from common.game import GameType
from league.models import League, LeagueUser
from org.models import Organization, OrgUser, OrgUserGameMmr
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    Season,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)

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
    number = (
        Season.objects.filter(league=league)
        .order_by("-number")
        .values_list("number", flat=True)
        .first()
        or 0
    ) + 1
    fields: dict[str, Any] = {"number": number, "name": f"Season {number}"}
    fields.update(overrides)
    season = Season.objects.create(league=league, **fields)
    Division.objects.create(season=season, name="Main", order=0, is_default=True)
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
