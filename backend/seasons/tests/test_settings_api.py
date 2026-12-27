from structlog.testing import capture_logs

from seasons.models import LeagueSeasonSettings
from seasons.selectors import seasons_enabled
from seasons.tests.fixtures import make_org_league
from seasons.tests.test_permissions_matrix import (
    SETTINGS_GET_ROWS,
    SETTINGS_PUT_ROWS,
    MatrixCase,
    settings_url,
)


class SettingsApiTest(MatrixCase):
    def test_get_defaults_disabled_without_row(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).delete()
        response = self.client_for("league_admin").get(settings_url(self.league))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"enabled": False})
        self.assertFalse(
            LeagueSeasonSettings.objects.filter(league=self.league).exists()
        )
        self.assertFalse(seasons_enabled(self.league))

    def test_put_enables_and_records_updated_by(self) -> None:
        _, league = make_org_league(enabled=False)
        LeagueSeasonSettings.objects.filter(league=league).delete()
        league.admins.add(self.roles["league_admin"])
        client = self.client_for("league_admin")
        response = client.put(settings_url(league), {"enabled": True}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"enabled": True})
        row = LeagueSeasonSettings.objects.get(league=league)
        self.assertTrue(row.enabled)
        self.assertEqual(row.updated_by, self.roles["league_admin"])
        self.assertTrue(seasons_enabled(league))

        response = client.put(settings_url(league), {"enabled": False}, format="json")
        self.assertEqual(response.json(), {"enabled": False})
        self.assertFalse(seasons_enabled(league))

    def test_put_rejects_non_boolean(self) -> None:
        client = self.client_for("league_admin")
        for body in ({}, {"enabled": "yes"}, {"enabled": 1}, {"enabled": None}):
            with self.subTest(body=body):
                response = client.put(settings_url(self.league), body, format="json")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(set(response.json()), {"detail", "code"})
        self.assertTrue(seasons_enabled(self.league))

    def test_put_requires_league_admin(self) -> None:
        self.assert_rows(
            SETTINGS_PUT_ROWS,
            lambda c: c.put(
                settings_url(self.league), {"enabled": False}, format="json"
            ),
        )

    def test_get_requires_league_admin(self) -> None:
        self.assert_rows(SETTINGS_GET_ROWS, lambda c: c.get(settings_url(self.league)))

    def test_put_logs_settings_event(self) -> None:
        with capture_logs() as logs:
            response = self.client_for("league_admin").put(
                settings_url(self.league), {"enabled": False}, format="json"
            )
        self.assertEqual(response.status_code, 200)
        entries = [e for e in logs if e["event"] == "seasons_toggled"]
        self.assertEqual(len(entries), 1, logs)
        entry = entries[0]
        self.assertEqual(entry["system"], "seasons")
        self.assertEqual(entry["subsystem"], "settings")
        self.assertEqual(entry["league_id"], self.league.pk)
        self.assertIs(entry["enabled"], False)
        self.assertIs(entry["previous"], True)
        self.assertEqual(entry["actor_id"], self.roles["league_admin"].pk)
