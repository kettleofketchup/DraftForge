from collections.abc import Callable
from datetime import datetime, time, timedelta
from typing import Any, Final, NoReturn

from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone

from app.cache_utils import invalidate_obj
from app.models import CustomUser
from common.utils import isTestEnvironment
from league.models import League, LeagueUser
from notifications.models import NotificationPreference
from org.models import Organization, OrgUser
from seasons.api_schemas import (
    MemberRefWithRole,
    ReportedGame,
    ResultRequest,
    SeasonCreate,
    SeasonTemplateWrite,
    TeamDecision,
    TeamRegistration,
)
from seasons.errors import season_error
from seasons.models import (
    LeagueSeasonSettings,
    Season,
    SeasonMatch,
    SeasonTeam,
    SeasonTemplate,
)
from seasons.models.choices import MatchStatus, SeasonStatus
from seasons.notices.schemas import default_notifications, disabled_notifications
from seasons.services.lifecycle import create_season, transition
from seasons.services.registration import decide, register_team
from seasons.services.reschedule import propose, staff_set_time
from seasons.services.results import confirm, enter_result, report, respond_report
from seasons.services.schedule import generate_next_swiss_round
from seasons.services.templates import create_template
from tests.data.models import TestLeague, TestOrganization, TestUser
from tests.data.seasons import (
    DEMO_SCENARIOS,
    DEMO_SEASON_DISABLED_LEAGUES,
    DEMO_SEASON_LEAGUES,
    DEMO_SEASON_ORGS,
    DEMO_SEASON_USERS,
    DEMO_TEAM_NAMES,
    SCENARIOS,
    SEASON_DISABLED_LEAGUES,
    SEASON_LEAGUES,
    SEASON_ORGS,
    SEASON_USER_PK_LAST,
    SEASON_USERS,
    TEAM_COUNTS,
    TEMPLATE_NAME,
    TEMPLATES_CHANNEL_ID,
    TEMPLATES_CHANNEL_NAME,
    TEMPLATES_GUILD_ID,
    TEMPLATES_PERMISSION_SCENARIO,
    TEMPLATES_PING_ROLE_ID,
    TEMPLATES_PING_ROLE_NAME,
)
from tests.populate.utils import ensure_league_user, ensure_org_user

Users = dict[str, CustomUser]
PUBLIC_KEYS: tuple[str, ...] = (
    "admin",
    "staff",
    "captainA",
    "captainB",
    "captainC",
    "captainD",
    "player",
    "freeCaptain",
    "member",
    "pendingMember",
    "outsider",
)


DEMO_PUBLIC_KEYS: dict[str, tuple[str, ...]] = {
    "demo_organizer": (
        "admin",
        "staff",
        "team1_captain",
        "team2_captain",
        "team3_captain",
        "team4_captain",
    ),
    "demo_captains": (
        "admin",
        "staff",
        "captainA",
        "captainB",
        "free_player",
        "free_star",
    ),
}
WINTER_CUP = "Winter Cup"
SPRING_CUP = "Spring Cup"
SPRING_TEAM_A = "Radiant Rush Academy"
DEMO_ROSTER_FIELDS: Final[dict[str, int]] = {
    "roster_min": 5,
    "roster_max": 7,
    "team_mmr_total_cap": 25000,
    "player_mmr_cap": 6500,
}
DEMO_EXTRA_MEMBERS: Final[dict[int, list[str]]] = {
    n: [f"team{n}_p3", f"team{n}_p4", f"team{n}_p5"] for n in range(1, 5)
}
SWISS_RULES: Final[dict[str, Any]] = {
    "format": "swiss",
    "swiss_rounds": 3,
    "match_best_of": 2,
}
SYNCED_MMR: Final[dict[str, int]] = {"team4_p5": 3800}


def _guard(scenario: str) -> None:
    if not isTestEnvironment():
        raise ValueError("test_environment_required")
    if scenario not in SCENARIOS + DEMO_SCENARIOS:
        raise ValueError("unknown_season_scenario")


def _is_demo(scenario: str) -> bool:
    return scenario in DEMO_SCENARIOS


def _org_fixture(scenario: str) -> TestOrganization:
    return DEMO_SEASON_ORGS[scenario] if _is_demo(scenario) else SEASON_ORGS[scenario]


def _league_fixtures(scenario: str) -> tuple[TestLeague, TestLeague]:
    if _is_demo(scenario):
        return DEMO_SEASON_LEAGUES[scenario], DEMO_SEASON_DISABLED_LEAGUES[scenario]
    return SEASON_LEAGUES[scenario], SEASON_DISABLED_LEAGUES[scenario]


def _user_fixtures(scenario: str) -> dict[str, TestUser]:
    return DEMO_SEASON_USERS[scenario] if _is_demo(scenario) else SEASON_USERS[scenario]


def _clear(org: Organization) -> None:
    Season.objects.filter(league__organization=org).delete()
    LeagueUser.objects.filter(league__organization=org).delete()
    SeasonTemplate.objects.filter(league__organization=org).delete()
    preferences = list(NotificationPreference.objects.filter(organization=org))
    NotificationPreference.objects.filter(organization=org).delete()
    for preference in preferences:
        invalidate_obj(preference)


def _users(scenario: str) -> Users:
    users: Users = {}
    for role, fixture in _user_fixtures(scenario).items():
        if (
            CustomUser.objects.filter(pk=fixture.pk)
            .exclude(username=fixture.username)
            .exists()
        ):
            raise ValueError("season_fixture_user_collision")
        user, _ = CustomUser.objects.update_or_create(
            pk=fixture.pk,
            defaults={
                "username": fixture.username,
                "discordId": None,
                "is_staff": False,
                "is_superuser": False,
                "is_active": True,
            },
        )
        user.set_unusable_password()
        user.save(update_fields=["password"])
        if fixture.nickname is not None and user.nickname != fixture.nickname:
            user.nickname = fixture.nickname
        users[role] = user
    return users


def _league(fixture: TestLeague, org: Organization, enabled: bool) -> League:
    if League.objects.filter(pk=fixture.pk).exclude(name=fixture.name).exists():
        raise ValueError("season_fixture_league_collision")
    league, _ = League.objects.update_or_create(
        pk=fixture.pk,
        defaults={
            "name": fixture.name,
            "organization": org,
            "steam_league_id": fixture.steam_league_id,
            "timezone": fixture.timezone,
        },
    )
    settings, _ = LeagueSeasonSettings.objects.get_or_create(league=league)
    if settings.enabled != enabled:
        settings.enabled = enabled
        settings.save()
    return league


def _org(scenario: str, users: Users) -> tuple[Organization, League, League]:
    fixture = _org_fixture(scenario)
    if Organization.objects.filter(pk=fixture.pk).exclude(name=fixture.name).exists():
        raise ValueError("season_fixture_org_collision")
    org, _ = Organization.objects.update_or_create(
        pk=fixture.pk,
        defaults={
            "name": fixture.name,
            "owner": users["admin"],
            "timezone": fixture.timezone,
            "discord_server_id": fixture.discord_server_id or "",
            "members_private": False,
        },
    )
    org.admins.set([users["admin"]])
    org.staff.clear()
    invalidate_obj(org)
    fixtures = _user_fixtures(scenario)
    for role, user in users.items():
        if role == "outsider":
            OrgUser.objects.filter(organization=org, user=user).delete()
            continue
        member = ensure_org_user(user, org, mmr=fixtures[role].mmr)
        if not member.is_active:
            member.is_active = True
            member.save(update_fields=["is_active"])
    main_fixture, disabled_fixture = _league_fixtures(scenario)
    league = _league(main_fixture, org, enabled=scenario != "demo_organizer")
    disabled = _league(disabled_fixture, org, enabled=False)
    league.admins.clear()
    league.staff.set([users["staff"]])
    disabled.admins.clear()
    disabled.staff.clear()
    invalidate_obj(league)
    invalidate_obj(disabled)
    return org, league, disabled


def _now() -> datetime:
    return timezone.now().replace(second=0, microsecond=0)


def _slot_fields(slot: datetime) -> dict[str, Any]:
    return {
        "match_weekday": (slot.weekday() + 1) % 7,
        "match_time": time(slot.hour, slot.minute),
        "timezone": "UTC",
        "season_starts_at": slot - timedelta(hours=1),
    }


def _create_silent(league: League, admin: CustomUser, data: SeasonCreate) -> Season:
    season = create_season(league, admin, data)
    season.notifications = disabled_notifications()
    season.save(update_fields=["notifications"])
    return season


def _register(
    season: Season,
    captain: CustomUser,
    name: str,
    members: list[CustomUser],
    now: datetime,
) -> SeasonTeam:
    return register_team(
        season,
        captain,
        TeamRegistration(
            name=name,
            members=[MemberRefWithRole(user_id=user.pk) for user in members],
        ),
        now=now,
    )


def _approve(team: SeasonTeam, admin: CustomUser, now: datetime) -> SeasonTeam:
    return decide(team, admin, TeamDecision(status="approved"), now=now)


def _team_season(
    league: League,
    users: Users,
    scenario: str,
    name: str,
    slot: datetime,
    *,
    team_names: list[str] | None = None,
    extra_members: dict[int, list[str]] | None = None,
    started_at: datetime | None = None,
    **config: Any,
) -> Season:
    admin = users["admin"]
    extras = extra_members or {}
    count = len(team_names) if team_names is not None else TEAM_COUNTS[scenario]
    registered_at = started_at or slot - timedelta(hours=3)
    season = _create_silent(
        league,
        admin,
        SeasonCreate.model_validate(
            {"name": name, "roster_min": 2, "roster_max": 3, **_slot_fields(slot)}
            | config
        ),
    )
    season = transition(season, "registration_open", admin, now=registered_at)
    for n in range(1, count + 1):
        team = _register(
            season,
            users[f"team{n}_captain"],
            team_names[n - 1] if team_names is not None else f"{name} Team {n}",
            [users[f"team{n}_p2"]] + [users[role] for role in extras.get(n, [])],
            registered_at,
        )
        _approve(team, admin, registered_at)
    season = transition(season, "registration_closed", admin, now=registered_at)
    return transition(
        season, "regular_season", admin, now=started_at or slot - timedelta(hours=2)
    )


def _games(winner_id: int, count: int) -> list[ReportedGame]:
    return [ReportedGame(winner_team_id=winner_id) for _ in range(count)]


def _round(season: Season, round_n: int) -> list[SeasonMatch]:
    return list(
        SeasonMatch.objects.filter(
            season=season, stage="regular", round=round_n
        ).order_by("position")
    )


def _build_registration(league: League, users: Users, now: datetime) -> Season:
    admin = users["admin"]
    season = _create_silent(
        league,
        admin,
        SeasonCreate(
            name="Season Fixture Registration",
            roster_min=2,
            roster_max=3,
            registration_opens_at=now - timedelta(days=1),
            registration_closes_at=now + timedelta(days=14),
            roster_lock_at=now + timedelta(days=14),
            season_starts_at=now + timedelta(days=21),
            timezone="UTC",
        ),
    )
    season = transition(season, "registration_open", admin, now=now)
    approved = _register(
        season,
        users["captainB"],
        "Season Reg Approved",
        [users["approvedPlayer"]],
        now,
    )
    _approve(approved, admin, now)
    _register(
        season, users["captainA"], "Season Reg Pending", [users["pendingMember"]], now
    )
    return season


def _build_regular(league: League, users: Users, now: datetime) -> Season:
    first = now - timedelta(days=5)
    season = _team_season(
        league,
        users,
        "regular",
        "Season Fixture Regular",
        first,
        format="swiss",
        swiss_rounds=5,
        match_best_of=2,
    )
    staff = users["staff"]
    for match in _round(season, 1):
        if match.team_b_id is not None:
            enter_result(
                match,
                staff,
                ResultRequest(games=_games(match.team_a_id, 2)),
                now=first + timedelta(hours=3),
            )
    generate_next_swiss_round(
        season, users["admin"], now=now - timedelta(days=4), expected_round=2
    )
    p1, p2, p3 = _round(season, 2)[:3]
    staff_set_time(p1, staff, now - timedelta(hours=2))
    report(
        p1,
        _captain(p1.team_a_id),
        _games(p1.team_a_id, 2),
        now=now - timedelta(hours=1),
    )
    staff_set_time(p2, staff, now - timedelta(hours=2))
    propose(p3, _captain(p3.team_a_id), now + timedelta(days=1, hours=1), now=now)
    return season


def _build_playoffs(league: League, users: Users, now: datetime) -> Season:
    first = now - timedelta(days=29)
    season = _team_season(
        league,
        users,
        "playoffs",
        "Season Fixture Playoffs",
        first,
        format="single_round_robin",
        match_best_of=1,
        playoff_size=4,
        playoff_best_of=3,
    )
    order = {team.pk: n for n, team in enumerate(season.teams.order_by("pk"), start=1)}
    for round_n in range(1, 4):
        for match in _round(season, round_n):
            if match.team_b_id is None:
                continue
            assert match.team_a_id is not None and match.scheduled_at is not None
            winner = min(match.team_a_id, match.team_b_id, key=order.__getitem__)
            enter_result(
                match,
                users["staff"],
                ResultRequest(games=_games(winner, 1)),
                now=match.scheduled_at + timedelta(hours=3),
            )
    return transition(season, "playoffs", users["admin"], now=now - timedelta(days=14))


def _build_templates(league: League, users: Users, now: datetime) -> Season:
    create_template(
        league,
        users["admin"],
        SeasonTemplateWrite(
            name=TEMPLATE_NAME,
            is_default=True,
            roster_min=2,
            roster_max=3,
            timezone="UTC",
            **SWISS_RULES,
        ),
    )
    season = _team_season(
        league,
        users,
        "templates",
        "Season Fixture Templates",
        now + timedelta(days=5),
        started_at=now,
        **SWISS_RULES,
    )
    Season.objects.filter(pk=season.pk).update(notifications=default_notifications())
    season.refresh_from_db()
    return season


BUILDERS: dict[str, Callable[[League, Users, datetime], Season]] = {
    "registration": _build_registration,
    "regular": _build_regular,
    "playoffs": _build_playoffs,
    "templates": _build_templates,
}


def _build_demo_organizer(league: League, users: Users, now: datetime) -> None:
    return None


def _captains_matches(
    season: Season, captain: CustomUser
) -> tuple[SeasonMatch | None, SeasonMatch | None]:
    team_id = SeasonTeam.objects.get(season=season, captain=captain).pk
    first = next(
        (m for m in _round(season, 1) if team_id in (m.team_a_id, m.team_b_id)),
        None,
    )
    if first is None:
        return None, None
    pair = {first.team_a_id, first.team_b_id}
    rematch = (
        SeasonMatch.objects.filter(season=season, stage="regular", round__gt=1)
        .filter(team_a_id__in=pair, team_b_id__in=pair)
        .order_by("round")
        .first()
    )
    return first, rematch


def _ensure_league_members(league: League, users: Users) -> None:
    org_users = {
        ou.user_id: ou
        for ou in OrgUser.objects.filter(
            organization_id=league.organization_id,
            user_id__in=[u.pk for u in users.values()],
        )
    }
    for user in users.values():
        ensure_league_user(user, org_users[user.pk], league)


def _build_demo_captains(league: League, users: Users, now: datetime) -> Season:
    admin = users["admin"]
    slot = now - timedelta(days=2)
    _ensure_league_members(league, users)
    winter = _team_season(
        league,
        users,
        "demo_captains",
        WINTER_CUP,
        slot,
        team_names=list(DEMO_TEAM_NAMES),
        extra_members=DEMO_EXTRA_MEMBERS,
        format="double_round_robin",
        match_best_of=3,
        **DEMO_ROSTER_FIELDS,
    )
    first, rematch = _captains_matches(winter, users["team1_captain"])
    if (
        first is None
        or rematch is None
        or first.status != "scheduled"
        or first.scheduled_at is None
        or first.scheduled_at > now
        or rematch.scheduled_at is None
        or rematch.scheduled_at <= now + timedelta(hours=1)
    ):
        raise ValueError("season_demo_match_missing")
    for match in _round(winter, 1):
        if match.pk == first.pk or match.team_b_id is None:
            continue
        assert match.team_a_id is not None
        enter_result(
            match,
            users["staff"],
            ResultRequest(games=_games(match.team_a_id, 2)),
            now=slot + timedelta(hours=3),
        )
    spring = _create_silent(
        league,
        admin,
        SeasonCreate(
            name=SPRING_CUP,
            registration_opens_at=now - timedelta(days=1),
            registration_closes_at=now + timedelta(days=14),
            roster_lock_at=now + timedelta(days=14),
            season_starts_at=now + timedelta(days=21),
            timezone="UTC",
            **DEMO_ROSTER_FIELDS,
        ),
    )
    spring = transition(spring, "registration_open", admin, now=now)
    _register(
        spring,
        users["team1_captain"],
        SPRING_TEAM_A,
        [users[f"spring_p{n}"] for n in range(2, 5)],
        now,
    )
    return winter


DEMO_BUILDERS: dict[str, Callable[[League, Users, datetime], Season | None]] = {
    "demo_organizer": _build_demo_organizer,
    "demo_captains": _build_demo_captains,
}


def _captain(team_id: int | None) -> CustomUser:
    return SeasonTeam.objects.select_related("captain").get(pk=team_id).captain


def _bound(matches: list[SeasonMatch]) -> dict[str, CustomUser]:
    first, second = matches[0], matches[1]
    return {
        "captainA": _captain(first.team_a_id),
        "captainB": _captain(first.team_b_id),
        "captainC": _captain(second.team_a_id),
        "captainD": _captain(second.team_b_id),
    }


def _roles(scenario: str, season: Season, users: Users) -> dict[str, CustomUser]:
    if scenario == "registration":
        return users
    roles = {k: users[k] for k in ("admin", "staff", "outsider")}
    if scenario == "regular":
        p1, p2, p3 = _round(season, 2)[:3]
        roles |= {
            "captainA": _captain(p1.team_a_id),
            "captainB": _captain(p2.team_a_id),
            "captainC": _captain(p3.team_a_id),
            "captainD": _captain(p3.team_b_id),
        }
    elif scenario == "templates":
        roles |= _bound(_round(season, 1)) | {"player": users["team1_p2"]}
    else:
        semis = list(
            SeasonMatch.objects.filter(
                season=season, stage="playoff", round=1
            ).order_by("position")
        )
        roles |= _bound(semis)
    return roles


def season_scenario_data(scenario: str) -> dict[str, Any]:
    _guard(scenario)
    league = League.objects.get(pk=SEASON_LEAGUES[scenario].pk)
    disabled = League.objects.get(pk=SEASON_DISABLED_LEAGUES[scenario].pk)
    season = Season.objects.filter(league=league).order_by("-number").first()
    if season is None:
        raise ValueError("season_fixture_missing")
    users = {
        role: CustomUser.objects.get(pk=fixture.pk)
        for role, fixture in SEASON_USERS[scenario].items()
    }
    roles = _roles(scenario, season, users)
    data: dict[str, Any] = {
        "league_pk": league.pk,
        "disabled_league_pk": disabled.pk,
        "season_pk": season.pk,
        "users": {
            key: {"pk": roles[key].pk, "username": roles[key].username}
            for key in PUBLIC_KEYS
            if key in roles
        },
    }
    if scenario == "templates":
        template = SeasonTemplate.objects.get(league=league, name=TEMPLATE_NAME)
        data |= {"template_pk": template.pk, "channel_id": TEMPLATES_CHANNEL_ID}
    return data


def _demo_users(scenario: str) -> Users:
    return {
        role: CustomUser.objects.get(pk=fixture.pk)
        for role, fixture in _user_fixtures(scenario).items()
    }


def _public_users(scenario: str, users: Users) -> dict[str, dict[str, Any]]:
    return {
        key: {
            "pk": users[key].pk,
            "username": users[key].username,
            "nickname": users[key].nickname,
        }
        for key in DEMO_PUBLIC_KEYS[scenario]
    }


def _captains_data(league: League, users: Users) -> dict[str, Any]:
    winter = Season.objects.get(league=league, name=WINTER_CUP)
    spring = Season.objects.get(league=league, name=SPRING_CUP)
    captain_a = users["team1_captain"]
    first, rematch = _captains_matches(winter, captain_a)
    if first is None or rematch is None or rematch.default_slot_at is None:
        raise ValueError("season_demo_match_missing")
    team_a = SeasonTeam.objects.get(season=winter, captain=captain_a)
    opponent_id = first.team_b_id if first.team_a_id == team_a.pk else first.team_a_id
    team_b = SeasonTeam.objects.select_related("captain").get(pk=opponent_id)
    spring_team = SeasonTeam.objects.get(season=spring, captain=captain_a)
    roles = users | {"captainA": captain_a, "captainB": team_b.captain}
    return {
        "season_pk": winter.pk,
        "registration_season_pk": spring.pk,
        "spring_team_pk": spring_team.pk,
        "match_pks": {"report": first.pk, "reschedule": rematch.pk},
        "reschedule_default_slot_at": rematch.default_slot_at.isoformat(),
        "teams": {"captainA": team_a.name, "captainB": team_b.name},
        "users": _public_users("demo_captains", roles),
    }


def demo_scenario_data(scenario: str) -> dict[str, Any]:
    _guard(scenario)
    if not _is_demo(scenario):
        raise ValueError("unknown_season_scenario")
    main_fixture, disabled_fixture = _league_fixtures(scenario)
    league = League.objects.get(pk=main_fixture.pk)
    disabled = League.objects.get(pk=disabled_fixture.pk)
    users = _demo_users(scenario)
    base: dict[str, Any] = {
        "league_pk": league.pk,
        "disabled_league_pk": disabled.pk,
    }
    if scenario == "demo_captains":
        return base | _captains_data(league, users)
    season = Season.objects.filter(league=league).order_by("-number").first()
    return base | {
        "season_pk": season.pk if season is not None else None,
        "users": _public_users(scenario, users),
    }


def seed_discord_caches() -> None:
    """Answer every Discord read of the templates server from the cache."""
    cache.set_many(
        {
            f"discord_channels_{TEMPLATES_GUILD_ID}": [
                {
                    "id": TEMPLATES_CHANNEL_ID,
                    "name": TEMPLATES_CHANNEL_NAME,
                    "type": 0,
                    "type_label": "text",
                    "parent_id": None,
                }
            ],
            f"discord_roles_{TEMPLATES_GUILD_ID}": [
                {
                    "id": TEMPLATES_PING_ROLE_ID,
                    "name": TEMPLATES_PING_ROLE_NAME,
                    "color": 0,
                    "mentionable": True,
                    "position": 1,
                    "permissions": "0",
                }
            ],
            f"discord_perm_fixture:{TEMPLATES_GUILD_ID}": TEMPLATES_PERMISSION_SCENARIO,
        },
        timeout=None,
    )


@transaction.atomic
def reset_season_scenario(scenario: str, *, force: bool = True) -> dict[str, Any]:
    _guard(scenario)
    users = _users(scenario)
    org, league, _ = _org(scenario, users)
    demo = _is_demo(scenario)
    if force or not Season.objects.filter(league=league).exists():
        _clear(org)
        if demo:
            DEMO_BUILDERS[scenario](league, users, _now())
        else:
            BUILDERS[scenario](league, users, _now())
    if scenario == "templates":
        seed_discord_caches()
    return demo_scenario_data(scenario) if demo else season_scenario_data(scenario)


SEASON_DEMO_SEASON_MISSING: Final = "season_demo_season_missing"
SEASON_DEMO_WRONG_STATUS: Final = "season_demo_wrong_status"
DISPUTE_REASON: Final = "We won game 2 - Steam match 7712345681"


def _wrong_status(detail: str) -> NoReturn:
    raise season_error(SEASON_DEMO_WRONG_STATUS, detail)


def _demo_season(scenario: str) -> Season:
    seasons = Season.objects.filter(league_id=DEMO_SEASON_LEAGUES[scenario].pk)
    if scenario == "demo_captains":
        seasons = seasons.filter(name=WINTER_CUP)
    season = seasons.order_by("-number").first()
    if season is None:
        raise season_error(SEASON_DEMO_SEASON_MISSING, "The demo season is missing.")
    return season


def _require_status(season: Season, status: str) -> None:
    if season.status != status:
        _wrong_status(f"The demo season must be in {status}, not {season.status}.")


def _register_teams() -> dict[str, Any]:
    season = _demo_season("demo_organizer")
    _require_status(season, SeasonStatus.REGISTRATION_OPEN)
    if season.teams.exists():
        _wrong_status("The demo teams are already registered.")
    users = _demo_users("demo_organizer")
    now = timezone.now()
    team_pks = [
        _register(
            season,
            users[f"team{n}_captain"],
            name,
            [users[f"team{n}_p2"]] + [users[r] for r in DEMO_EXTRA_MEMBERS[n]],
            now,
        ).pk
        for n, name in enumerate(DEMO_TEAM_NAMES, start=1)
    ]
    org = Organization.objects.get(pk=DEMO_SEASON_ORGS["demo_organizer"].pk)
    for role, mmr in SYNCED_MMR.items():
        ensure_org_user(users[role], org, mmr=mmr)
    return {"team_pks": team_pks}


def _report_round_one() -> dict[str, Any]:
    season = _demo_season("demo_organizer")
    _require_status(season, SeasonStatus.REGULAR_SEASON)
    matches = [m for m in _round(season, 1) if m.status == MatchStatus.SCHEDULED]
    if len(matches) < 2:
        _wrong_status("Round 1 needs two scheduled matches.")
    played, disputed = matches[0], matches[1]
    for match in (played, disputed):
        assert match.team_a_id is not None and match.team_b_id is not None
    a, b = played.team_a_id, played.team_b_id
    report(
        played,
        _captain(a),
        [
            ReportedGame(winner_team_id=a, steam_match_id=7712345678),
            ReportedGame(winner_team_id=b, steam_match_id=7712345679),
            ReportedGame(winner_team_id=a, steam_match_id=7712345680),
        ],
    )
    respond_report(played, _captain(b), agree=True)
    c, d = disputed.team_a_id, disputed.team_b_id
    report(
        disputed,
        _captain(c),
        [
            ReportedGame(winner_team_id=c, steam_match_id=7712345683),
            ReportedGame(winner_team_id=c, steam_match_id=7712345684),
        ],
    )
    respond_report(disputed, _captain(d), agree=False, reason=DISPUTE_REASON)
    names = dict(season.teams.values_list("pk", "name"))
    return {
        "confirm_pk": played.pk,
        "dispute_pk": disputed.pk,
        "matches": {
            str(m.pk): {"team_a": names[m.team_a_id], "team_b": names[m.team_b_id]}
            for m in (played, disputed)
        },
    }


def _finish_regular() -> dict[str, Any]:
    season = _demo_season("demo_organizer")
    _require_status(season, SeasonStatus.REGULAR_SEASON)
    staff = _demo_users("demo_organizer")["staff"]
    open_matches = SeasonMatch.objects.filter(
        season=season,
        stage="regular",
        status__in=[MatchStatus.SCHEDULED, MatchStatus.REPORTED],
        team_a__isnull=False,
        team_b__isnull=False,
    ).order_by("round", "position")
    for match in open_matches:
        assert match.team_a_id is not None and match.team_b_id is not None
        assert match.scheduled_at is not None
        enter_result(
            match,
            staff,
            ResultRequest(games=_games(min(match.team_a_id, match.team_b_id), 2)),
            now=match.scheduled_at + timedelta(hours=3),
        )
    return {"ok": True}


def _confirm_report() -> dict[str, Any]:
    season = _demo_season("demo_captains")
    users = _demo_users("demo_captains")
    match, _ = _captains_matches(season, users["team1_captain"])
    if match is None or match.status != MatchStatus.REPORTED:
        _wrong_status("The captains' match has no report to confirm.")
    confirm(match, users["staff"])
    return {"ok": True}


DEMO_STEPS: Final[dict[tuple[str, str], Callable[[], dict[str, Any]]]] = {
    ("demo_organizer", "register_teams"): _register_teams,
    ("demo_organizer", "report_round_one"): _report_round_one,
    ("demo_organizer", "finish_regular"): _finish_regular,
    ("demo_captains", "confirm_report"): _confirm_report,
}


@transaction.atomic
def apply_demo_step(scenario: str, step: str) -> dict[str, Any]:
    _guard(scenario)
    return DEMO_STEPS[(scenario, step)]()


def _reserve_user_range() -> None:
    if connection.vendor != "sqlite":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE sqlite_sequence SET seq = MAX(seq, %s) WHERE name = %s",
            [SEASON_USER_PK_LAST, CustomUser._meta.db_table],
        )


def populate_seasons_data(force: bool = False) -> None:
    _guard(SCENARIOS[0])
    for scenario in SCENARIOS + DEMO_SCENARIOS:
        reset_season_scenario(scenario, force=force)
    _reserve_user_range()
