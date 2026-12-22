from django.test import SimpleTestCase

from events.rosters.gates import gate_distance, roster_distance
from events.rosters.schemas import GateSpec
from events.tests.rosters.helpers import mmr_gate


def _gate(**kwargs: object) -> GateSpec:
    return GateSpec.model_validate(mmr_gate(**kwargs))  # type: ignore[arg-type]


class GateDistanceTests(SimpleTestCase):
    def test_distance_table(self) -> None:
        cases: list[tuple[str, GateSpec, int | None, int | None]] = [
            ("inside min only", _gate(min=4000), 4000, 0),
            ("far above min only", _gate(min=4000), 9000, 0),
            ("one under", _gate(min=4000), 3999, 1),
            ("exactly one band", _gate(min=4000), 3500, 1),
            ("just past one band", _gate(min=4000), 3499, 2),
            ("last band", _gate(min=4000), 3000, 2),
            ("beyond band_count", _gate(min=4000), 2999, None),
            ("above max", _gate(max=3000), 3001, 1),
            ("inside both", _gate(min=2000, max=3000), 2500, 0),
            ("below both", _gate(min=2000, max=3000), 1900, 1),
            ("no bands", _gate(min=4000, band_count=0), 3999, None),
            ("missing out of range", _gate(min=4000), None, None),
            (
                "missing last tier",
                _gate(min=4000, band_count=3, on_missing="last_tier"),
                None,
                3,
            ),
        ]
        for name, gate, value, expected in cases:
            with self.subTest(name):
                self.assertEqual(gate_distance(gate, value), expected)

    def test_roster_distance_is_the_worst_gate(self) -> None:
        gates = [
            mmr_gate(min=4000),
            mmr_gate(metric="dota_battle_cup_tier", min=5, band_size=1, band_count=3),
        ]
        values = {"dota_mmr_verified": 3600, "dota_battle_cup_tier": 3}
        self.assertEqual(roster_distance(gates, values), 2)

    def test_failing_any_gate_is_out_of_range(self) -> None:
        gates = [
            mmr_gate(min=4000),
            mmr_gate(metric="dota_battle_cup_tier", min=5, band_size=1, band_count=0),
        ]
        values = {"dota_mmr_verified": 4500, "dota_battle_cup_tier": 3}
        self.assertIsNone(roster_distance(gates, values))

    def test_no_gates_is_inside(self) -> None:
        self.assertEqual(roster_distance([], {}), 0)
