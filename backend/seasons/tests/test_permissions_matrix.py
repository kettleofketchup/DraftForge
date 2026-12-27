from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.test import TestCase
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League
from org.models import Organization, OrgUser
from seasons.models import Division, LeagueSeasonSettings, Season
from seasons.tests.fixtures import make_org_league, make_org_member, make_season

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


def draft_rows(admin_ok: int) -> list[Row]:
    return [
        Row(role, frozenset({admin_ok}) if role in ADMINS else frozenset({404}))
        for role in ROLES
    ]


def settings_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/settings/"


def seasons_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/"


def season_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/"


def transition_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/transition/"


def divisions_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/divisions/"


def division_url(division: Division) -> str:
    return f"/api/seasons/{division.season_id}/divisions/{division.pk}/"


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
