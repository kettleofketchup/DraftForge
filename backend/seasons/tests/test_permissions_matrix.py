from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from django.db.models import F
from django.test import TestCase
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League
from org.models import Organization, OrgUser
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
    SeasonTemplate,
)
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
    start_season,
)
from tests.cache import flush_run_cache

ROLES: tuple[str, ...] = (
    "anon",
    "user",
    "member",
    "captain",
    "departed_captain",
    "staff",
    "departed_staff",
    "league_admin",
    "org_admin",
    "departed_admin",
    "site_admin",
)
DENIED_ANON: frozenset[int] = frozenset({401, 403})


def _depart(user: CustomUser, org: Organization) -> None:
    OrgUser.objects.filter(user=user, organization=org).update(is_active=False)


def make_role_users(org: Organization, league: League) -> dict[str, CustomUser | None]:
    roles: dict[str, CustomUser | None] = {"anon": None}
    roles["user"] = CustomUser.objects.create_user(
        username=f"season_outsider_{league.pk}", password="x"
    )
    roles["member"] = make_org_member(org, league, league_member=True)
    roles["captain"] = make_org_member(org, league, league_member=True)
    roles["departed_captain"] = make_org_member(org, league, league_member=True)
    _depart(roles["departed_captain"], org)

    staff = make_org_member(org, league)
    league.staff.add(staff)
    roles["staff"] = staff
    departed_staff = make_org_member(org, league)
    league.staff.add(departed_staff)
    _depart(departed_staff, org)
    roles["departed_staff"] = departed_staff

    league_admin = make_org_member(org, league)
    league.admins.add(league_admin)
    roles["league_admin"] = league_admin
    org_admin = make_org_member(org, league)
    org.admins.add(org_admin)
    roles["org_admin"] = org_admin
    departed_admin = make_org_member(org, league)
    league.admins.add(departed_admin)
    _depart(departed_admin, org)
    roles["departed_admin"] = departed_admin

    roles["site_admin"] = CustomUser.objects.create_user(
        username=f"season_site_admin_{league.pk}", password="x", is_staff=True
    )
    return roles


def attach_role_teams(
    roles: dict[str, CustomUser | None], season: Season
) -> dict[str, SeasonTeam]:
    captain = roles["captain"]
    departed = roles["departed_captain"]
    assert captain is not None and departed is not None
    return {
        "captain": make_team(season, captain, status="approved"),
        "departed_captain": make_team(season, departed, status="approved"),
    }


@dataclass(frozen=True)
class Row:
    role: str
    expected: frozenset[int]


def rows(allowed: set[str], ok: int = 200) -> list[Row]:
    out: list[Row] = []
    for role in ROLES:
        if role in allowed:
            out.append(Row(role, frozenset({ok})))
        elif role == "anon":
            out.append(Row(role, DENIED_ANON))
        else:
            out.append(Row(role, frozenset({403})))
    return out


ADMINS: set[str] = {"league_admin", "org_admin", "site_admin"}
SETTINGS_GET_ROWS: list[Row] = rows(ADMINS)
SETTINGS_PUT_ROWS: list[Row] = rows(ADMINS)


PUBLIC_ROWS: list[Row] = [Row(role, frozenset({200})) for role in ROLES]
NOT_FOUND_ROWS: list[Row] = [Row(role, frozenset({404})) for role in ROLES]
SEASON_CREATE_ROWS: list[Row] = rows(ADMINS, ok=201)
SEASON_PATCH_ROWS: list[Row] = rows(ADMINS)
SEASON_DELETE_ROWS: list[Row] = rows(ADMINS, ok=204)
TRANSITION_ROWS: list[Row] = rows(ADMINS)
DIVISION_CREATE_ROWS: list[Row] = rows(ADMINS, ok=201)
DIVISION_PATCH_ROWS: list[Row] = rows(ADMINS)
DIVISION_DELETE_ROWS: list[Row] = rows(ADMINS, ok=204)


TEMPLATE_LIST_ROWS: list[Row] = rows(ADMINS)
TEMPLATE_CREATE_ROWS: list[Row] = rows(ADMINS, ok=201)
TEMPLATE_PUT_ROWS: list[Row] = rows(ADMINS)
TEMPLATE_DELETE_ROWS: list[Row] = rows(ADMINS, ok=204)
SAVE_AS_TEMPLATE_ROWS: list[Row] = rows(ADMINS, ok=201)
NOTIFICATION_OPTIONS_ROWS: list[Row] = rows(ADMINS)
NOTIFICATIONS_GET_ROWS: list[Row] = rows(ADMINS)
NOTIFICATIONS_PUT_ROWS: list[Row] = rows(ADMINS)
DISCORD_CHANNELS_ROWS: list[Row] = rows(ADMINS)
DISCORD_ROLES_ROWS: list[Row] = rows(ADMINS)
DISCORD_CHECKS_ROWS: list[Row] = rows(ADMINS)
MY_NOTIFICATIONS_ROWS: list[Row] = rows(set(ROLES) - {"anon"})


CAPTAIN_ROLES: set[str] = ADMINS | {"captain"}
PICKER_ROLES: set[str] = ADMINS | {"member", "captain", "staff"}


def draft_rows(admin_ok: int) -> list[Row]:
    return [
        Row(role, frozenset({admin_ok}) if role in ADMINS else frozenset({404}))
        for role in ROLES
    ]


def settings_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/settings/"


def seasons_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/"


def templates_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/templates/"


def template_url(league: League, template_id: int) -> str:
    return f"{templates_url(league)}{template_id}/"


def save_as_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/save-as-template/"


def notification_options_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/notification-options/"


def discord_channels_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/discord/channels/"


def discord_roles_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/discord/roles/"


def discord_checks_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/discord/permission-checks/"


def notifications_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/notifications/"


def my_notifications_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/my-notifications/"


def season_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/"


def transition_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/transition/"


def divisions_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/divisions/"


def division_url(division: Division) -> str:
    return f"/api/seasons/{division.season_id}/divisions/{division.pk}/"


def teams_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/teams/"


def team_url(team: SeasonTeam) -> str:
    return f"/api/seasons/{team.season_id}/teams/{team.pk}/"


def members_url(team: SeasonTeam) -> str:
    return f"{team_url(team)}members/"


def member_url(team: SeasonTeam, user: CustomUser) -> str:
    return f"{team_url(team)}members/{user.pk}/"


def withdraw_url(team: SeasonTeam) -> str:
    return f"{team_url(team)}withdraw/"


def decision_url(team: SeasonTeam) -> str:
    return f"{team_url(team)}decision/"


def team_division_url(team: SeasonTeam) -> str:
    return f"{team_url(team)}division/"


def eligible_url(season: Season, q: str = "") -> str:
    return f"/api/seasons/{season.pk}/eligible-users/?q={q}"


class MatrixCase(TestCase):
    org: Organization
    league: League
    roles: dict[str, CustomUser | None]

    @classmethod
    def setUpTestData(cls) -> None:
        cls.org, cls.league = make_org_league(enabled=True)
        cls.roles = make_role_users(cls.org, cls.league)

    def client_for(self, role: str) -> APIClient:
        client = APIClient()
        user = self.roles[role]
        if user is not None:
            client.force_authenticate(user)
        return client

    def assert_rows(self, rows_: list[Row], call: Callable[[APIClient], Any]) -> None:
        self.assertEqual({r.role for r in rows_}, set(ROLES))
        for row in rows_:
            with self.subTest(role=row.role):
                response = call(self.client_for(row.role))
                self.assertIn(response.status_code, row.expected, response.content)


class SettingsMatrixTest(MatrixCase):
    def test_settings_get(self) -> None:
        self.assert_rows(SETTINGS_GET_ROWS, lambda c: c.get(settings_url(self.league)))

    def test_settings_put(self) -> None:
        self.assert_rows(
            SETTINGS_PUT_ROWS,
            lambda c: c.put(
                settings_url(self.league), {"enabled": True}, format="json"
            ),
        )

    def test_settings_toggle_allowed_when_disabled(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        client = self.client_for("league_admin")
        self.assertEqual(client.get(settings_url(self.league)).status_code, 200)
        response = client.put(
            settings_url(self.league), {"enabled": True}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_unknown_league_404(self) -> None:
        client = self.client_for("site_admin")
        self.assertEqual(
            client.get("/api/leagues/999999/seasons/settings/").status_code, 404
        )


class SeasonsMatrixTest(MatrixCase):
    def fresh(self, status: str = "registration_open") -> Season:
        return make_season(self.league, status=status)

    def extra_division(self, season: Season) -> Division:
        return Division.objects.create(
            season=season, name=f"Div {Division.objects.count()}", order=5
        )

    def test_list_public(self) -> None:
        self.fresh()
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(seasons_url(self.league)))

    def test_create(self) -> None:
        self.assert_rows(
            SEASON_CREATE_ROWS,
            lambda c: c.post(seasons_url(self.league), {}, format="json"),
        )

    def test_detail_public(self) -> None:
        season = self.fresh()
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(season_url(season)))
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(divisions_url(season)))

    def test_patch(self) -> None:
        season = self.fresh()
        self.assert_rows(
            SEASON_PATCH_ROWS,
            lambda c: c.patch(season_url(season), {"name": "Renamed"}, format="json"),
        )

    def test_delete(self) -> None:
        self.assert_rows(
            SEASON_DELETE_ROWS,
            lambda c: c.delete(season_url(self.fresh("cancelled"))),
        )

    def test_transition(self) -> None:
        self.assert_rows(
            TRANSITION_ROWS,
            lambda c: c.post(
                transition_url(self.fresh()),
                {"to": "registration_closed"},
                format="json",
            ),
        )

    def test_division_writes(self) -> None:
        season = self.fresh()
        self.assert_rows(
            DIVISION_CREATE_ROWS,
            lambda c: c.post(
                divisions_url(season),
                {"name": f"New {Division.objects.count()}"},
                format="json",
            ),
        )
        division = self.extra_division(season)
        self.assert_rows(
            DIVISION_PATCH_ROWS,
            lambda c: c.patch(division_url(division), {"order": 3}, format="json"),
        )
        self.assert_rows(
            DIVISION_DELETE_ROWS,
            lambda c: c.delete(division_url(self.extra_division(season))),
        )

    def test_draft_season_hidden_from_non_admins(self) -> None:
        season = self.fresh("draft")
        division = self.extra_division(season)
        self.assert_rows(draft_rows(200), lambda c: c.get(season_url(season)))
        self.assert_rows(draft_rows(200), lambda c: c.get(divisions_url(season)))
        self.assert_rows(
            draft_rows(200),
            lambda c: c.patch(season_url(season), {"name": "Draft"}, format="json"),
        )
        self.assert_rows(
            draft_rows(204), lambda c: c.delete(season_url(self.fresh("draft")))
        )
        self.assert_rows(
            draft_rows(200),
            lambda c: c.post(
                transition_url(self.fresh("draft")),
                {"to": "registration_open"},
                format="json",
            ),
        )
        self.assert_rows(
            draft_rows(201),
            lambda c: c.post(
                divisions_url(season),
                {"name": f"D {Division.objects.count()}"},
                format="json",
            ),
        )
        self.assert_rows(
            draft_rows(200),
            lambda c: c.patch(division_url(division), {"order": 2}, format="json"),
        )
        self.assert_rows(
            draft_rows(204),
            lambda c: c.delete(division_url(self.extra_division(season))),
        )

    def test_disabled_league_writes_404_reads_200(self) -> None:
        season = self.fresh()
        division = self.extra_division(season)
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(seasons_url(self.league)))
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(season_url(season)))
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(divisions_url(season)))
        writes: list[Callable[[APIClient], Any]] = [
            lambda c: c.post(seasons_url(self.league), {}, format="json"),
            lambda c: c.patch(season_url(season), {"name": "X"}, format="json"),
            lambda c: c.delete(season_url(season)),
            lambda c: c.post(
                transition_url(season), {"to": "registration_closed"}, format="json"
            ),
            lambda c: c.post(divisions_url(season), {"name": "Off"}, format="json"),
            lambda c: c.patch(division_url(division), {"order": 1}, format="json"),
            lambda c: c.delete(division_url(division)),
        ]
        for call in writes:
            self.assert_rows(NOT_FOUND_ROWS, call)
        self.assertTrue(Season.objects.filter(pk=season.pk).exists())

    def test_unknown_ids_404(self) -> None:
        client = self.client_for("site_admin")
        self.assertEqual(client.get("/api/leagues/999999/seasons/").status_code, 404)
        self.assertEqual(client.get("/api/seasons/999999/").status_code, 404)
        other = self.fresh()
        division = self.extra_division(self.fresh())
        response = client.patch(
            f"/api/seasons/{other.pk}/divisions/{division.pk}/",
            {"order": 1},
            format="json",
        )
        self.assertEqual(response.status_code, 404)


class TemplatesMatrixTest(MatrixCase):
    def fresh(self) -> SeasonTemplate:
        return SeasonTemplate.objects.create(league=self.league, name=self.name())

    def name(self) -> str:
        return f"Template {SeasonTemplate.objects.count()}"

    def test_list(self) -> None:
        self.fresh()
        self.assert_rows(
            TEMPLATE_LIST_ROWS, lambda c: c.get(templates_url(self.league))
        )

    def test_create(self) -> None:
        self.assert_rows(
            TEMPLATE_CREATE_ROWS,
            lambda c: c.post(
                templates_url(self.league), {"name": self.name()}, format="json"
            ),
        )

    def test_replace(self) -> None:
        template = self.fresh()
        self.assert_rows(
            TEMPLATE_PUT_ROWS,
            lambda c: c.put(
                template_url(self.league, template.pk),
                {"name": self.name()},
                format="json",
            ),
        )

    def test_delete(self) -> None:
        self.assert_rows(
            TEMPLATE_DELETE_ROWS,
            lambda c: c.delete(template_url(self.league, self.fresh().pk)),
        )

    def test_save_as(self) -> None:
        season = make_season(self.league, status="registration_open")
        self.assert_rows(
            SAVE_AS_TEMPLATE_ROWS,
            lambda c: c.post(
                save_as_url(season),
                {"name": self.name(), "notifications_enabled": True},
                format="json",
            ),
        )

    def test_unknown_league_404(self) -> None:
        client = self.client_for("site_admin")
        self.assertEqual(
            client.get("/api/leagues/999999/seasons/templates/").status_code, 404
        )


class NotificationsMatrixTest(MatrixCase):
    def test_options(self) -> None:
        self.assert_rows(
            NOTIFICATION_OPTIONS_ROWS,
            lambda c: c.get(notification_options_url(self.league)),
        )

    def test_season_config(self) -> None:
        season = make_season(self.league, status="registration_open")
        self.assert_rows(
            NOTIFICATIONS_GET_ROWS, lambda c: c.get(notifications_url(season))
        )
        self.assert_rows(
            NOTIFICATIONS_PUT_ROWS,
            lambda c: c.put(notifications_url(season), {}, format="json"),
        )

    def test_draft_season_hidden_from_non_admins(self) -> None:
        season = make_season(self.league, status="draft")
        self.assert_rows(draft_rows(200), lambda c: c.get(notifications_url(season)))
        self.assert_rows(
            draft_rows(200),
            lambda c: c.put(notifications_url(season), {}, format="json"),
        )

    def test_my_notifications(self) -> None:
        body = {"updates_muted": True}
        for status, expected in (
            ("registration_open", MY_NOTIFICATIONS_ROWS),
            ("draft", draft_rows(200)),
        ):
            season = make_season(self.league, status=status)
            self.assert_rows(expected, lambda c: c.get(my_notifications_url(season)))
            self.assert_rows(
                expected,
                lambda c: c.put(my_notifications_url(season), body, format="json"),
            )

    def test_unknown_ids_404(self) -> None:
        client = self.client_for("site_admin")
        for url in (
            "/api/leagues/999999/seasons/notification-options/",
            "/api/seasons/999999/notifications/",
            "/api/seasons/999999/my-notifications/",
        ):
            self.assertEqual(client.get(url).status_code, 404)


class DiscordListsMatrixTest(MatrixCase):
    def setUp(self) -> None:
        guild = "900000000000000001"
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=guild)
        self.enterContext(
            patch("seasons.notices.targets.channels.guild_channels", return_value=[])
        )
        self.enterContext(
            patch("seasons.notices.targets.roles.guild_roles", return_value=[])
        )
        self.enterContext(
            patch("seasons.views.discord.roles.with_above_bot", return_value=[])
        )
        self.enterContext(
            patch(
                "seasons.views.discord.permissions.run_preview",
                side_effect=lambda *_: Response({}),
            )
        )

    def test_lists(self) -> None:
        self.assert_rows(
            DISCORD_CHANNELS_ROWS, lambda c: c.get(discord_channels_url(self.league))
        )
        self.assert_rows(
            DISCORD_ROLES_ROWS, lambda c: c.get(discord_roles_url(self.league))
        )

    def test_permission_checks(self) -> None:
        check = {"key": "post", "action": "announcement", "channel_id": None}
        body = {"checks": [check]}
        self.assert_rows(
            DISCORD_CHECKS_ROWS,
            lambda c: c.post(discord_checks_url(self.league), body, format="json"),
        )


class TeamsMatrixTest(MatrixCase):
    season: Season
    teams: dict[str, SeasonTeam]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season = make_season(cls.league, status="registration_open", roster_min=1)
        cls.teams = attach_role_teams(cls.roles, cls.season)

    def setUp(self) -> None:
        flush_run_cache()

    def tearDown(self) -> None:
        flush_run_cache()

    def new_member(self, team: SeasonTeam | None = None) -> CustomUser:
        user = make_org_member(self.org, self.league)
        if team is not None:
            SeasonTeamMember.objects.create(team=team, user=user, role="player")
        return user

    def captain_team(self) -> SeasonTeam:
        return self.teams["captain"]

    def pending_team(self, season: Season | None = None) -> SeasonTeam:
        return make_team(season or self.season, self.new_member(), status="pending")

    def captained_in_fresh_season(
        self, status: str = "registration_open"
    ) -> SeasonTeam:
        season = make_season(self.league, status=status, roster_min=1)
        captain = self.roles["captain"]
        assert captain is not None
        return make_team(season, captain, status="approved")

    def test_team_list_and_detail_public(self) -> None:
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(teams_url(self.season)))
        team = self.captain_team()
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(team_url(team)))

    def test_eligible_users(self) -> None:
        self.assert_rows(
            rows(PICKER_ROLES), lambda c: c.get(eligible_url(self.season, "x"))
        )

    def test_register(self) -> None:
        expected = {r.role: r for r in rows(ADMINS | {"member", "staff"}, ok=201)}
        expected["captain"] = Row("captain", frozenset({400}))
        expected["departed_captain"] = Row("departed_captain", frozenset({403}))
        expected["site_admin"] = Row("site_admin", frozenset({403}))
        self.assert_rows(
            list(expected.values()),
            lambda c: c.post(
                teams_url(self.season),
                {"name": f"Reg {SeasonTeam.objects.count()}", "members": []},
                format="json",
            ),
        )

    def test_roster_writes(self) -> None:
        team = self.captain_team()
        self.assert_rows(
            rows(CAPTAIN_ROLES, ok=201),
            lambda c: c.post(
                members_url(team), {"user_id": self.new_member().pk}, format="json"
            ),
        )
        self.assert_rows(
            rows(CAPTAIN_ROLES),
            lambda c: c.patch(
                member_url(team, self.new_member(team)),
                {"role": "substitute"},
                format="json",
            ),
        )
        self.assert_rows(
            rows(CAPTAIN_ROLES, ok=204),
            lambda c: c.delete(member_url(team, self.new_member(team))),
        )
        self.assert_rows(
            rows(CAPTAIN_ROLES),
            lambda c: c.patch(
                team_url(team),
                {"name": f"Renamed {_suffix()}"},
                format="json",
            ),
        )

    def test_withdraw(self) -> None:
        self.assert_rows(
            rows(CAPTAIN_ROLES),
            lambda c: c.post(withdraw_url(self.captained_in_fresh_season())),
        )

    def test_decision_and_division(self) -> None:
        self.assert_rows(
            rows(ADMINS),
            lambda c: c.post(
                decision_url(self.pending_team()),
                {"status": "rejected"},
                format="json",
            ),
        )
        division = Division.objects.create(season=self.season, name="Side", order=3)
        self.assert_rows(
            rows(ADMINS),
            lambda c: c.post(
                team_division_url(self.pending_team()),
                {"division_id": division.pk},
                format="json",
            ),
        )

    def test_self_removal_allowed_for_member(self) -> None:
        team = self.captain_team()
        member = self.new_member(team)
        client = APIClient()
        client.force_authenticate(member)
        self.assertEqual(client.delete(member_url(team, member)).status_code, 204)

    def test_departed_captain_loses_roster_powers(self) -> None:
        team = self.teams["departed_captain"]
        client = self.client_for("departed_captain")
        mate = self.new_member(team)
        calls = [
            lambda: client.post(
                members_url(team), {"user_id": self.new_member().pk}, format="json"
            ),
            lambda: client.patch(
                member_url(team, mate), {"role": "substitute"}, format="json"
            ),
            lambda: client.delete(member_url(team, mate)),
            lambda: client.patch(team_url(team), {"name": "Ghost"}, format="json"),
            lambda: client.post(withdraw_url(team)),
        ]
        for call in calls:
            with self.subTest(call=call):
                self.assertEqual(call().status_code, 403)
        team.refresh_from_db()
        self.assertEqual(team.status, "approved")

    def test_captain_cannot_reach_other_team_member(self) -> None:
        other = self.pending_team()
        victim = self.new_member(other)
        mine = self.captain_team()
        client = self.client_for("captain")
        self.assertEqual(client.delete(member_url(mine, victim)).status_code, 404)
        self.assertEqual(
            client.patch(
                member_url(mine, victim), {"role": "substitute"}, format="json"
            ).status_code,
            404,
        )
        self.assertEqual(client.delete(member_url(other, victim)).status_code, 403)
        self.assertTrue(
            SeasonTeamMember.objects.filter(
                team=other, user=victim, active=True, role="player"
            ).exists()
        )

    def test_foreign_division_in_body_refused(self) -> None:
        other_season = make_season(self.league, status="registration_open")
        foreign = other_season.divisions.get(is_default=True)
        _, other_league = make_org_league()
        far = make_season(other_league).divisions.get(is_default=True)
        client = self.client_for("league_admin")
        for division in (foreign, far):
            team = self.pending_team()
            with self.subTest(division=division.pk):
                response = client.post(
                    decision_url(team),
                    {"status": "approved", "division_id": division.pk},
                    format="json",
                )
                self.assertIn(response.status_code, {400, 404})
                response = client.post(
                    team_division_url(team),
                    {"division_id": division.pk},
                    format="json",
                )
                self.assertIn(response.status_code, {400, 404})
                team.refresh_from_db()
                self.assertEqual((team.status, team.division_id), ("pending", None))

    def test_draft_season_team_routes_hidden(self) -> None:
        draft = make_season(self.league, status="draft", roster_min=1)
        team = make_team(draft, self.new_member(), status="pending")
        self.assert_rows(draft_rows(200), lambda c: c.get(teams_url(draft)))
        self.assert_rows(draft_rows(200), lambda c: c.get(team_url(team)))
        self.assert_rows(draft_rows(200), lambda c: c.get(eligible_url(draft, "x")))
        register_rows = [
            Row(r.role, frozenset({403})) if r.role == "site_admin" else r
            for r in draft_rows(400)
        ]
        self.assert_rows(
            register_rows,
            lambda c: c.post(
                teams_url(draft), {"name": "Draft", "members": []}, format="json"
            ),
        )
        self.assert_rows(
            draft_rows(201),
            lambda c: c.post(
                members_url(team), {"user_id": self.new_member().pk}, format="json"
            ),
        )
        self.assert_rows(
            draft_rows(200),
            lambda c: c.patch(
                member_url(team, self.new_member(team)),
                {"role": "substitute"},
                format="json",
            ),
        )
        self.assert_rows(
            draft_rows(204),
            lambda c: c.delete(member_url(team, self.new_member(team))),
        )
        self.assert_rows(
            draft_rows(200),
            lambda c: c.patch(
                team_url(team), {"name": f"D {_suffix()}"}, format="json"
            ),
        )
        self.assert_rows(
            draft_rows(200),
            lambda c: c.post(
                team_division_url(team),
                {"division_id": draft.divisions.get(is_default=True).pk},
                format="json",
            ),
        )
        self.assert_rows(
            draft_rows(200),
            lambda c: c.post(
                withdraw_url(make_team(draft, self.new_member(), status="pending"))
            ),
        )
        self.assert_rows(
            draft_rows(200),
            lambda c: c.post(
                decision_url(make_team(draft, self.new_member(), status="pending")),
                {"status": "rejected"},
                format="json",
            ),
        )

    def test_disabled_league_team_writes_404(self) -> None:
        team = self.captain_team()
        mate = self.new_member(team)
        pending = self.pending_team()
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(teams_url(self.season)))
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(team_url(team)))
        writes: list[Callable[[APIClient], Any]] = [
            lambda c: c.get(eligible_url(self.season, "x")),
            lambda c: c.post(
                teams_url(self.season), {"name": "Off", "members": []}, format="json"
            ),
            lambda c: c.patch(team_url(team), {"name": "Off"}, format="json"),
            lambda c: c.post(members_url(team), {"user_id": mate.pk}, format="json"),
            lambda c: c.patch(
                member_url(team, mate), {"role": "substitute"}, format="json"
            ),
            lambda c: c.delete(member_url(team, mate)),
            lambda c: c.post(withdraw_url(team)),
            lambda c: c.post(
                decision_url(pending), {"status": "rejected"}, format="json"
            ),
            lambda c: c.post(
                team_division_url(pending),
                {"division_id": self.season.divisions.get(is_default=True).pk},
                format="json",
            ),
        ]
        for call in writes:
            self.assert_rows(NOT_FOUND_ROWS, call)
        team.refresh_from_db()
        self.assertEqual(team.status, "approved")


def _suffix() -> int:
    return SeasonTeam.objects.count() + SeasonTeamMember.objects.count()


def matches_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/matches/"


def match_url(match: SeasonMatch) -> str:
    return f"/api/seasons/{match.season_id}/matches/{match.pk}/"


def generate_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/schedule/generate/"


GENERATE_ROWS: list[Row] = rows(ADMINS, ok=201)


class MatchesMatrixTest(MatrixCase):
    season: Season
    match: SeasonMatch

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, _ = make_closed_season(cls.org, cls.league, 4)
        start_season(cls.season)
        cls.match = SeasonMatch.objects.filter(season=cls.season).first()

    def swiss_ready(self) -> Season:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=3
        )
        start_season(season)
        complete_round(season, 1)
        return season

    def test_match_reads_public(self) -> None:
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(matches_url(self.season)))
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(match_url(self.match)))

    def test_generate(self) -> None:
        self.assert_rows(
            GENERATE_ROWS,
            lambda c: c.post(generate_url(self.swiss_ready()), {}, format="json"),
        )

    def test_draft_season_match_routes_hidden(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="draft")
        self.assert_rows(draft_rows(200), lambda c: c.get(matches_url(self.season)))
        self.assert_rows(draft_rows(200), lambda c: c.get(match_url(self.match)))
        self.assert_rows(
            draft_rows(400),
            lambda c: c.post(generate_url(self.season), {}, format="json"),
        )

    def test_disabled_league_match_routes(self) -> None:
        ready = self.swiss_ready()
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(matches_url(self.season)))
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(match_url(self.match)))
        self.assert_rows(
            NOT_FOUND_ROWS, lambda c: c.post(generate_url(ready), {}, format="json")
        )
        self.assertFalse(SeasonMatch.objects.filter(season=ready, round=2).exists())


def report_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}report/"


def respond_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}report/respond/"


def confirm_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}confirm/"


def reject_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}reject-report/"


def result_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}result/"


def cancel_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}cancel/"


STAFF_ROLES: set[str] = ADMINS | {"staff"}
REPORT_ROWS: list[Row] = rows({"captain"})
RESPOND_ROWS: list[Row] = rows({"captain"})
STAFF_RESULT_ROWS: list[Row] = rows(STAFF_ROLES)
CANCEL_ROWS: list[Row] = rows(ADMINS)


class ResultsMatrixTest(MatrixCase):
    season: Season
    teams: dict[str, SeasonTeam]
    opponent: SeasonTeam

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, built = make_closed_season(cls.org, cls.league, 2)
        cls.teams = attach_role_teams(cls.roles, cls.season)
        cls.opponent = built[0]
        start_season(cls.season)

    def fresh_match(
        self,
        a: SeasonTeam | None = None,
        b: SeasonTeam | None = None,
        *,
        reported_by: SeasonTeam | None = None,
        season: Season | None = None,
    ) -> SeasonMatch:
        a = a or self.teams["captain"]
        b = b or self.opponent
        status = "reported" if reported_by is not None else "scheduled"
        extra: dict[str, Any] = {}
        if reported_by is not None:
            extra = {
                "reported_games": [
                    {"winner_team_id": reported_by.pk, "steam_match_id": None}
                ]
                * 2,
                "reported_by_team": reported_by,
            }
        return SeasonMatch.objects.create(
            season=season or self.season,
            division=a.division,
            stage="regular",
            round=50,
            position=SeasonMatch.objects.count() + 1,
            team_a=a,
            team_b=b,
            best_of=2,
            default_slot_at=timezone.now() - timedelta(days=1),
            scheduled_at=timezone.now() - timedelta(days=1),
            status=status,
            **extra,
        )

    def win(self, team: SeasonTeam) -> dict[str, Any]:
        return {"games": [{"winner_team_id": team.pk}] * 2}

    def test_report(self) -> None:
        self.assert_rows(
            REPORT_ROWS,
            lambda c: c.post(
                report_url(self.fresh_match()),
                self.win(self.teams["captain"]),
                format="json",
            ),
        )

    def test_respond(self) -> None:
        self.assert_rows(
            RESPOND_ROWS,
            lambda c: c.post(
                respond_url(self.fresh_match(reported_by=self.opponent)),
                {"agree": True},
                format="json",
            ),
        )

    def test_departed_captain_cannot_report_or_respond(self) -> None:
        departed = self.teams["departed_captain"]
        client = self.client_for("departed_captain")
        match = self.fresh_match(departed, self.opponent)
        response = client.post(report_url(match), self.win(departed), format="json")
        self.assertEqual(response.status_code, 403, response.content)
        reported = self.fresh_match(departed, self.opponent, reported_by=self.opponent)
        response = client.post(respond_url(reported), {"agree": True}, format="json")
        self.assertEqual(response.status_code, 403, response.content)
        reported.refresh_from_db()
        self.assertEqual(reported.report_response, "")

    def test_staff_endpoints(self) -> None:
        self.assert_rows(
            STAFF_RESULT_ROWS,
            lambda c: c.post(
                confirm_url(self.fresh_match(reported_by=self.opponent)),
                {},
                format="json",
            ),
        )
        self.assert_rows(
            STAFF_RESULT_ROWS,
            lambda c: c.post(
                reject_url(self.fresh_match(reported_by=self.opponent)),
                {},
                format="json",
            ),
        )
        self.assert_rows(
            STAFF_RESULT_ROWS,
            lambda c: c.post(
                result_url(self.fresh_match()), self.win(self.opponent), format="json"
            ),
        )

    def test_cancel(self) -> None:
        self.assert_rows(
            CANCEL_ROWS,
            lambda c: c.post(
                cancel_url(self.fresh_match()), {"reason": "void"}, format="json"
            ),
        )

    def test_conflict_of_interest_staff(self) -> None:
        staff = self.roles["staff"]
        assert staff is not None
        SeasonTeamMember.objects.create(
            team=self.opponent, user=staff, role="substitute"
        )
        client = self.client_for("staff")
        calls: list[Callable[[], Any]] = [
            lambda: client.post(
                confirm_url(self.fresh_match(reported_by=self.opponent)),
                {},
                format="json",
            ),
            lambda: client.post(
                reject_url(self.fresh_match(reported_by=self.opponent)),
                {},
                format="json",
            ),
            lambda: client.post(
                result_url(self.fresh_match()), self.win(self.opponent), format="json"
            ),
        ]
        for call in calls:
            with self.subTest(call=call):
                response = call()
                self.assertEqual(response.status_code, 403, response.content)
                self.assertEqual(response.json()["code"], "conflict_of_interest")
        admin = self.roles["league_admin"]
        SeasonTeamMember.objects.create(
            team=self.teams["captain"], user=admin, role="substitute"
        )
        response = self.client_for("league_admin").post(
            confirm_url(self.fresh_match(reported_by=self.opponent)), {}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_report_response_redaction(self) -> None:
        match = self.fresh_match(reported_by=self.opponent)
        SeasonMatch.objects.filter(pk=match.pk).update(
            report_response="disputed", report_dispute_reason="lag"
        )
        visible = {"captain", "staff"} | ADMINS
        for role in ROLES:
            with self.subTest(role=role):
                data = self.client_for(role).get(match_url(match)).json()
                expected = "disputed" if role in visible else None
                self.assertEqual(data["report_response"], expected)
                self.assertEqual(
                    data["reported_by_team_id"],
                    self.opponent.pk if role in visible else None,
                )

    def result_calls(self, season: Season) -> list[Callable[[APIClient], Any]]:
        captain = self.teams["captain"]
        return [
            lambda c: c.post(
                report_url(self.fresh_match(season=season)),
                self.win(captain),
                format="json",
            ),
            lambda c: c.post(
                respond_url(self.fresh_match(reported_by=self.opponent, season=season)),
                {"agree": True},
                format="json",
            ),
            lambda c: c.post(
                confirm_url(self.fresh_match(reported_by=self.opponent, season=season)),
                {},
                format="json",
            ),
            lambda c: c.post(
                reject_url(self.fresh_match(reported_by=self.opponent, season=season)),
                {},
                format="json",
            ),
            lambda c: c.post(
                result_url(self.fresh_match(season=season)),
                self.win(captain),
                format="json",
            ),
            lambda c: c.post(
                cancel_url(self.fresh_match(season=season)),
                {"reason": "void"},
                format="json",
            ),
        ]

    def test_disabled_league_result_routes_404(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        for call in self.result_calls(self.season):
            self.assert_rows(NOT_FOUND_ROWS, call)
        self.assertFalse(
            SeasonMatch.objects.filter(season=self.season)
            .exclude(status__in=["scheduled", "reported", "completed"])
            .exists()
        )

    def test_draft_season_result_routes_hidden(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="draft")
        expected_admin = (403, 403, 400, 400, 400, 400)
        for call, admin_code in zip(
            self.result_calls(self.season), expected_admin, strict=True
        ):
            self.assert_rows(draft_rows(admin_code), call)


def schedule_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}schedule/"


def propose_url(match: SeasonMatch) -> str:
    return f"{match_url(match)}reschedule/"


def proposal_respond_url(proposal: RescheduleProposal) -> str:
    return f"{match_url(proposal.match)}reschedule/{proposal.pk}/respond/"


def proposal_withdraw_url(proposal: RescheduleProposal) -> str:
    return f"{match_url(proposal.match)}reschedule/{proposal.pk}/withdraw/"


PROPOSE_ROWS: list[Row] = rows({"captain"}, ok=201)
PROPOSAL_RESPOND_ROWS: list[Row] = rows({"captain"})
PROPOSAL_WITHDRAW_ROWS: list[Row] = rows({"captain"})
SCHEDULE_SET_ROWS: list[Row] = rows(STAFF_ROLES)


class RescheduleMatrixTest(MatrixCase):
    season: Season
    teams: dict[str, SeasonTeam]
    opponent: SeasonTeam

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, built = make_closed_season(cls.org, cls.league, 2)
        cls.teams = attach_role_teams(cls.roles, cls.season)
        cls.opponent = built[0]
        start_season(cls.season)

    def slot(self) -> datetime:
        return (timezone.now() + timedelta(days=3)).replace(microsecond=0)

    def fresh_match(
        self,
        a: SeasonTeam | None = None,
        *,
        season: Season | None = None,
    ) -> SeasonMatch:
        a = a or self.teams["captain"]
        slot = self.slot()
        return SeasonMatch.objects.create(
            season=season or self.season,
            division=a.division,
            stage="regular",
            round=60,
            position=SeasonMatch.objects.count() + 1,
            team_a=a,
            team_b=self.opponent,
            best_of=2,
            default_slot_at=slot,
            scheduled_at=slot,
        )

    def fresh_proposal(
        self,
        by: SeasonTeam | None = None,
        a: SeasonTeam | None = None,
        *,
        season: Season | None = None,
    ) -> RescheduleProposal:
        match = self.fresh_match(a, season=season)
        return RescheduleProposal.objects.create(
            match=match,
            proposed_by_team=by or self.opponent,
            proposed_at=self.slot() + timedelta(days=1),
        )

    def propose_body(self) -> dict[str, str]:
        return {"proposed_at": (self.slot() + timedelta(days=1)).isoformat()}

    def schedule_body(self) -> dict[str, str]:
        return {"scheduled_at": (self.slot() + timedelta(days=9)).isoformat()}

    def test_propose(self) -> None:
        self.assert_rows(
            PROPOSE_ROWS,
            lambda c: c.post(
                propose_url(self.fresh_match()), self.propose_body(), format="json"
            ),
        )

    def test_respond(self) -> None:
        self.assert_rows(
            PROPOSAL_RESPOND_ROWS,
            lambda c: c.post(
                proposal_respond_url(self.fresh_proposal()),
                {"accept": True},
                format="json",
            ),
        )

    def test_withdraw(self) -> None:
        self.assert_rows(
            PROPOSAL_WITHDRAW_ROWS,
            lambda c: c.post(
                proposal_withdraw_url(self.fresh_proposal(self.teams["captain"])),
                {},
                format="json",
            ),
        )

    def test_schedule_set(self) -> None:
        self.assert_rows(
            SCHEDULE_SET_ROWS,
            lambda c: c.put(
                schedule_url(self.fresh_match()), self.schedule_body(), format="json"
            ),
        )

    def test_departed_captain_cannot_reschedule(self) -> None:
        departed = self.teams["departed_captain"]
        client = self.client_for("departed_captain")
        response = client.post(
            propose_url(self.fresh_match(departed)), self.propose_body(), format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)
        incoming = self.fresh_proposal(self.opponent, departed)
        response = client.post(
            proposal_respond_url(incoming), {"accept": True}, format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)
        own = self.fresh_proposal(departed, departed)
        response = client.post(proposal_withdraw_url(own), {}, format="json")
        self.assertEqual(response.status_code, 403, response.content)
        incoming.refresh_from_db()
        own.refresh_from_db()
        self.assertEqual((incoming.status, own.status), ("pending", "pending"))

    def test_conflict_of_interest_staff_schedule(self) -> None:
        staff = self.roles["staff"]
        assert staff is not None
        SeasonTeamMember.objects.create(
            team=self.opponent, user=staff, role="substitute"
        )
        match = self.fresh_match()
        response = self.client_for("staff").put(
            schedule_url(match), self.schedule_body(), format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["code"], "conflict_of_interest")
        match.refresh_from_db()
        self.assertEqual(match.scheduled_at, match.default_slot_at)
        admin = self.roles["league_admin"]
        SeasonTeamMember.objects.create(
            team=self.teams["captain"], user=admin, role="substitute"
        )
        response = self.client_for("league_admin").put(
            schedule_url(match), self.schedule_body(), format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    def reschedule_calls(self, season: Season) -> list[Callable[[APIClient], Any]]:
        return [
            lambda c: c.post(
                propose_url(self.fresh_match(season=season)),
                self.propose_body(),
                format="json",
            ),
            lambda c: c.post(
                proposal_respond_url(self.fresh_proposal(season=season)),
                {"accept": True},
                format="json",
            ),
            lambda c: c.post(
                proposal_withdraw_url(
                    self.fresh_proposal(self.teams["captain"], season=season)
                ),
                {},
                format="json",
            ),
            lambda c: c.put(
                schedule_url(self.fresh_match(season=season)),
                self.schedule_body(),
                format="json",
            ),
        ]

    def test_disabled_league_reschedule_routes_404(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        for call in self.reschedule_calls(self.season):
            self.assert_rows(NOT_FOUND_ROWS, call)
        self.assertFalse(
            RescheduleProposal.objects.filter(match__season=self.season)
            .exclude(status="pending")
            .exists()
        )
        self.assertFalse(
            SeasonMatch.objects.filter(season=self.season, round=60)
            .exclude(scheduled_at=F("default_slot_at"))
            .exists()
        )

    def test_draft_season_reschedule_routes_hidden(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="draft")
        expected_admin = (403, 403, 403, 400)
        for call, admin_code in zip(
            self.reschedule_calls(self.season), expected_admin, strict=True
        ):
            self.assert_rows(draft_rows(admin_code), call)


def standings_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/standings/"


def playoffs_generate_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/playoffs/generate/"


PLAYOFFS_GENERATE_ROWS: list[Row] = rows(ADMINS, ok=201)


def finish_regular(season: Season) -> None:
    rounds = SeasonMatch.objects.filter(season=season, stage="regular").values_list(
        "round", flat=True
    )
    for round_n in sorted(set(rounds)):
        complete_round(season, round_n)


class StandingsPlayoffsMatrixTest(MatrixCase):
    season: Season

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, _ = make_closed_season(cls.org, cls.league, 4)
        start_season(cls.season)
        complete_round(cls.season, 1)

    def ready(self) -> Season:
        season, _ = make_closed_season(self.org, self.league, 2, playoff_size=2)
        start_season(season)
        finish_regular(season)
        return season

    def test_standings_public(self) -> None:
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(standings_url(self.season)))

    def test_playoffs_generate(self) -> None:
        self.assert_rows(
            PLAYOFFS_GENERATE_ROWS,
            lambda c: c.post(playoffs_generate_url(self.ready()), {}, format="json"),
        )

    def test_disabled_league_standings_and_playoffs(self) -> None:
        ready = self.ready()
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assert_rows(PUBLIC_ROWS, lambda c: c.get(standings_url(self.season)))
        self.assert_rows(
            NOT_FOUND_ROWS,
            lambda c: c.post(playoffs_generate_url(ready), {}, format="json"),
        )
        self.assertFalse(SeasonMatch.objects.filter(stage="playoff").exists())

    def test_draft_season_standings_and_playoffs_hidden(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="draft")
        self.assert_rows(draft_rows(200), lambda c: c.get(standings_url(self.season)))
        self.assert_rows(
            draft_rows(400),
            lambda c: c.post(playoffs_generate_url(self.season), {}, format="json"),
        )


class HalfFilledPlayoffMatrixTest(MatrixCase):
    season: Season
    teams: dict[str, SeasonTeam]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, _ = make_closed_season(cls.org, cls.league, 2)
        cls.teams = attach_role_teams(cls.roles, cls.season)
        start_season(cls.season)

    def half(self) -> SeasonMatch:
        past = timezone.now() - timedelta(hours=1)
        team = self.teams["captain"]
        return SeasonMatch.objects.create(
            season=self.season,
            division=team.division,
            stage="playoff",
            round=70,
            position=SeasonMatch.objects.count() + 1,
            team_a=team,
            best_of=3,
            default_slot_at=past + timedelta(days=2),
            scheduled_at=past,
        )

    def assert_not_ready(
        self, allowed: set[str], call: Callable[[APIClient], Any]
    ) -> None:
        self.assert_rows(rows(allowed, ok=400), call)
        for role in allowed:
            with self.subTest(role=role):
                response = call(self.client_for(role))
                self.assertEqual(response.json()["code"], "match_not_ready")

    def test_half_filled_playoff_match_rows(self) -> None:
        win = {"games": [{"winner_team_id": self.teams["captain"].pk}] * 2}
        soon = (timezone.now() + timedelta(days=2)).isoformat()
        cases: list[tuple[set[str], Callable[[APIClient], Any]]] = [
            (
                STAFF_ROLES,
                lambda c: c.post(result_url(self.half()), win, format="json"),
            ),
            (
                STAFF_ROLES,
                lambda c: c.post(confirm_url(self.half()), {}, format="json"),
            ),
            (
                STAFF_ROLES,
                lambda c: c.put(
                    schedule_url(self.half()), {"scheduled_at": soon}, format="json"
                ),
            ),
            (
                {"captain"},
                lambda c: c.post(report_url(self.half()), win, format="json"),
            ),
            (
                {"captain"},
                lambda c: c.post(
                    propose_url(self.half()), {"proposed_at": soon}, format="json"
                ),
            ),
            (
                ADMINS,
                lambda c: c.post(
                    cancel_url(self.half()), {"reason": "x"}, format="json"
                ),
            ),
        ]
        for allowed, call in cases:
            self.assert_not_ready(allowed, call)
        self.assertEqual(
            set(
                SeasonMatch.objects.filter(stage="playoff").values_list(
                    "status", flat=True
                )
            ),
            {"scheduled"},
        )
