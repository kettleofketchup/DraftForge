from typing import Any
from unittest import mock

from django.db.models import Max
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import DraftTeam, HeroDraft
from events.models import Event
from league.models import League
from org.models import Organization, OrgLog
from org.theme.schemas import OrgThemeUpdate
from org.theme.service import clear_org_theme, get_org_theme, set_org_theme
from tests.data.org_theme import EDITOR_THEME, THEMED_THEME
from tests.populate.org_theme import org_theme_test_data, populate_org_theme_data
from tournament.models import Game, Team, Tournament
from tournament.services.ownership import tournament_organization

KEYS = {
    "themed_org_pk",
    "plain_org_pk",
    "editor_org_pk",
    "admin_pk",
    "staff_pk",
    "league_pk",
    "event_pk",
    "tournament_pk",
    "event_only_tournament_pk",
    "plain_tournament_pk",
    "herodraft_pk",
}


class OrgThemePopulateTest(TestCase):
    def setUp(self) -> None:
        populate_org_theme_data(force=True)
        self.data: dict[str, Any] = org_theme_test_data()

    def _tournament_org(self, key: str) -> int | None:
        org = tournament_organization(Tournament.objects.get(pk=self.data[key]))
        return org.pk if org else None

    def test_reruns_change_nothing(self) -> None:
        models = (
            CustomUser,
            Organization,
            OrgLog,
            League,
            Event,
            Tournament,
            Team,
            Game,
            HeroDraft,
            DraftTeam,
        )
        before = [model.objects.count() for model in models]
        for force in (False, True):
            populate_org_theme_data(force=force)
            self.assertEqual(org_theme_test_data(), self.data)
            self.assertEqual([model.objects.count() for model in models], before)

    def test_themes(self) -> None:
        self.assertEqual(set(self.data), KEYS)
        self.assertEqual(
            get_org_theme(self.data["themed_org_pk"]).model_dump(exclude_none=True),
            THEMED_THEME,
        )
        self.assertEqual(
            get_org_theme(self.data["editor_org_pk"]).model_dump(exclude_none=True),
            EDITOR_THEME,
        )
        self.assertIsNone(get_org_theme(self.data["plain_org_pk"]))

    def test_tournaments_belong_to_their_organization(self) -> None:
        themed = self.data["themed_org_pk"]
        self.assertEqual(self._tournament_org("tournament_pk"), themed)
        self.assertEqual(self._tournament_org("event_only_tournament_pk"), themed)
        self.assertEqual(
            self._tournament_org("plain_tournament_pk"), self.data["plain_org_pk"]
        )
        self.assertIsNone(
            Tournament.objects.get(pk=self.data["event_only_tournament_pk"]).league
        )

    def test_roles_and_pks(self) -> None:
        editor = Organization.objects.get(pk=self.data["editor_org_pk"])
        self.assertTrue(editor.admins.filter(pk=self.data["admin_pk"]).exists())
        self.assertTrue(editor.staff.filter(pk=self.data["staff_pk"]).exists())
        self.assertFalse(editor.admins.filter(pk=self.data["staff_pk"]).exists())
        # Auto-pk users continue from the highest pk, which must stay 9963.
        highest = CustomUser.objects.aggregate(pk=Max("pk"))["pk"]
        self.assertLess(highest, 9963)


# backend.urls mounts tests.urls only in a DEBUG test environment.
@override_settings(ROOT_URLCONF="tests.urls")
@mock.patch("tests.test_org_theme_fixture.isTestEnvironment", return_value=True)
class OrgThemeFixtureEndpointTest(TestCase):
    def setUp(self) -> None:
        populate_org_theme_data(force=True)
        self.client = APIClient()
        self.data: dict[str, Any] = org_theme_test_data()

    def test_data_returns_the_lookup(self, _env: mock.Mock) -> None:
        resp = self.client.get("/org-theme/data/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), self.data)

    def test_reset_restores_only_the_editor_organization(self, _env: mock.Mock) -> None:
        themed = Organization.objects.get(pk=self.data["themed_org_pk"])
        plain = Organization.objects.get(pk=self.data["plain_org_pk"])
        editor = Organization.objects.get(pk=self.data["editor_org_pk"])
        changed = OrgThemeUpdate(base="slate", accent="#112233")
        for org in (themed, plain, editor):
            set_org_theme(org, actor=None, config=changed)

        resp = self.client.post("/org-theme/reset/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), self.data)
        self.assertEqual(
            get_org_theme(editor.pk).model_dump(exclude_none=True), EDITOR_THEME
        )
        for org in (themed, plain):
            self.assertEqual(get_org_theme(org.pk).model_dump(), changed.model_dump())

        clear_org_theme(editor, actor=None)
        self.client.post("/org-theme/reset/")
        self.assertEqual(
            get_org_theme(editor.pk).model_dump(exclude_none=True), EDITOR_THEME
        )

    def test_both_are_404_outside_the_test_environment(self, env: mock.Mock) -> None:
        env.return_value = False
        self.assertEqual(self.client.get("/org-theme/data/").status_code, 404)
        self.assertEqual(self.client.post("/org-theme/reset/").status_code, 404)
