from django.test import TestCase, override_settings
from django.urls import resolve, reverse
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from tests.helpers.team_management_fixture import (
    TEAM_MANAGEMENT_TOURNAMENT_NAME,
    populate_team_management_tournament,
)
from tests.helpers.tournament_config import TEST_KEY_TO_NAME, TEST_TOURNAMENTS
from tests.populate.organizations import populate_organizations_and_leagues
from tests.test_auth import (
    RESET_FUNCTIONS,
    RESET_TOURNAMENT_NAMES,
    get_tournament_by_key,
    tournament_name_for_key,
)
from tournament.models import Tournament


class TournamentNameForKeyTests(TestCase):
    def test_every_resettable_key_resolves(self) -> None:
        keys = set(RESET_FUNCTIONS) | {config.key for config in TEST_TOURNAMENTS}
        unresolved = sorted(k for k in keys if tournament_name_for_key(k) is None)
        self.assertEqual(unresolved, [])

    def test_reset_tables_cover_the_same_keys(self) -> None:
        self.assertEqual(set(RESET_FUNCTIONS), set(RESET_TOURNAMENT_NAMES))

    def test_keys_in_both_tables_agree_on_name(self) -> None:
        for key in set(RESET_TOURNAMENT_NAMES) & set(TEST_KEY_TO_NAME):
            with self.subTest(key=key):
                self.assertEqual(RESET_TOURNAMENT_NAMES[key], TEST_KEY_TO_NAME[key])

    def test_unknown_key(self) -> None:
        self.assertIsNone(tournament_name_for_key("no_such_key"))


@override_settings(DEBUG=True, TEST=True, RELEASE=False)
class GetTournamentByKeyTests(TestCase):
    def setUp(self) -> None:
        populate_organizations_and_leagues()

    def get(self, key: str) -> Response:
        path = reverse("tournament-by-key", urlconf="tests.urls", args=[key])
        match = resolve(path, urlconf="tests.urls")
        self.assertIs(match.func, get_tournament_by_key)
        request = APIRequestFactory().get(f"/api/tests{path}")
        return match.func(request, **match.kwargs)

    def test_reset_only_key_not_created_yet_is_404_with_hint(self) -> None:
        resp = self.get("team_management")
        self.assertEqual(resp.status_code, 404)
        self.assertIn(TEAM_MANAGEMENT_TOURNAMENT_NAME, resp.data["error"])
        self.assertIn(
            "/api/tests/reset-tournament/team_management/", resp.data["error"]
        )
        self.assertFalse(
            Tournament.objects.nocache()
            .filter(name=TEAM_MANAGEMENT_TOURNAMENT_NAME)
            .exists()
        )

    def test_reset_only_key_returns_existing_tournament_without_rebuilding(
        self,
    ) -> None:
        existing = populate_team_management_tournament(force=True)
        for _ in range(2):
            resp = self.get("team_management")
            self.assertEqual(resp.status_code, 200, resp.data)
            self.assertEqual(resp.data["pk"], existing.pk)
        self.assertEqual(resp.data["name"], TEAM_MANAGEMENT_TOURNAMENT_NAME)
        self.assertEqual(
            Tournament.objects.nocache()
            .filter(name=TEAM_MANAGEMENT_TOURNAMENT_NAME)
            .count(),
            1,
        )

    def test_unknown_key_is_404(self) -> None:
        resp = self.get("no_such_key")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.data["error"], "Unknown tournament key: no_such_key")
