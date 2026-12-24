from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.test import TestCase
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League
from org.models import Organization, OrgUser
from seasons.models import LeagueSeasonSettings
from seasons.tests.fixtures import make_org_league, make_org_member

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


def settings_url(league: League) -> str:
    return f"/api/leagues/{league.pk}/seasons/settings/"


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
