from rest_framework.test import APIClient

from events.rosters.metrics import GATE_METRICS, gate_org_user, medal_ordinal
from events.tests.rosters.helpers import RosterTestCase


class GateMetricTests(RosterTestCase):
    def _values(self, **kwargs: object) -> dict[str, int | None]:
        user = self.member(**kwargs)  # type: ignore[arg-type]
        org_user = gate_org_user(self.org.pk, user.pk)
        return {key: m.resolve(org_user) for key, m in GATE_METRICS.items()}  # type: ignore[arg-type]

    def test_verified_and_reported(self) -> None:
        values = self._values(mmr=4200, reported=3900, battle_cup=6, medal="Ancient 2")
        self.assertEqual(values["dota_mmr_verified"], 4200)
        self.assertEqual(values["dota_mmr_reported"], 3900)
        self.assertEqual(values["dota_mmr_effective"], 4200)
        self.assertEqual(values["dota_battle_cup_tier"], 6)
        self.assertEqual(values["dota_medal_ordinal"], medal_ordinal("Ancient 2"))

    def test_effective_falls_back_to_reported(self) -> None:
        values = self._values(reported=3100)
        self.assertIsNone(values["dota_mmr_verified"])
        self.assertEqual(values["dota_mmr_effective"], 3100)

    def test_no_profile_is_missing(self) -> None:
        values = self._values()
        self.assertEqual(set(values.values()), {None})

    def test_medal_ordinal(self) -> None:
        self.assertEqual(medal_ordinal("Herald 1"), 1)
        self.assertEqual(medal_ordinal("Legend"), medal_ordinal("Legend 1"))
        self.assertGreater(
            medal_ordinal("Immortal") or 0, medal_ordinal("Divine 5") or 0
        )
        self.assertIsNone(medal_ordinal(""))
        self.assertIsNone(medal_ordinal("Wood"))

    def test_api_lists_metrics(self) -> None:
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get("/api/events/gate-metrics/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["key"] for row in response.json()],
            [
                "dota_mmr_verified",
                "dota_mmr_reported",
                "dota_mmr_effective",
                "dota_battle_cup_tier",
                "dota_medal_ordinal",
            ],
        )
        anonymous = APIClient().get("/api/events/gate-metrics/")
        self.assertIn(anonymous.status_code, (401, 403))
