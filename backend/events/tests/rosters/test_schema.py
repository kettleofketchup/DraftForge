import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, get_args

from django.test import SimpleTestCase
from pydantic import ValidationError

from events.constants import (
    MaybePlacement,
    MultiRosterFit,
    PreCullPromotion,
    RosterPlacement,
    SeatFillMode,
    SeatKind,
)
from events.rosters import schemas
from events.rosters.schemas import (
    EventRostersApi,
    RosterTemplate,
    template_error_messages,
)

ROLE_ID = "123456789012345678"


def _roster(**overrides: Any) -> dict[str, Any]:
    return {"key": "a", "name": "Roster A", "capacity": 10, **overrides}


def _template(*rosters: dict[str, Any]) -> dict[str, Any]:
    return {"rosters": list(rosters) or [_roster()]}


class RosterTemplateValidTest(SimpleTestCase):
    def test_minimal_template_fills_defaults(self) -> None:
        template = RosterTemplate.model_validate(_template())
        roster = template.rosters[0]
        self.assertEqual(roster.gates, [])
        self.assertEqual(roster.special_seats, [])

    def test_full_template_round_trips(self) -> None:
        raw = _template(
            _roster(
                gates=[
                    {
                        "metric": "dota_mmr_verified",
                        "unit": "mmr",
                        "min": 3000,
                        "max": None,
                        "band_size": 500,
                        "band_count": 2,
                        "on_missing": "out_of_range",
                    }
                ],
                special_seats=[
                    {"kind": "captain", "count": 2, "label": "Captains"},
                    {
                        "kind": "priority",
                        "count": 2,
                        "label": "Supporters",
                        "role_id": ROLE_ID,
                        "fill_mode": "auto_role",
                        "maybe_allowed": True,
                    },
                ],
            ),
            _roster(key="b", name="Roster B", capacity=4),
        )
        dumped = RosterTemplate.model_validate(raw).model_dump(mode="json")
        self.assertEqual(RosterTemplate.model_validate(dumped).model_dump(), dumped)
        self.assertEqual(dumped["rosters"][0]["special_seats"][1]["role_id"], ROLE_ID)

    def test_seats_may_fill_the_whole_capacity(self) -> None:
        RosterTemplate.model_validate(
            _template(
                _roster(capacity=2, special_seats=[{"kind": "reserved", "count": 2}])
            )
        )


class RosterTemplateInvalidTest(SimpleTestCase):
    def assertInvalid(self, raw: dict[str, Any], fragment: str) -> None:
        with self.assertRaises(ValidationError) as ctx:
            RosterTemplate.model_validate(raw)
        messages = " | ".join(template_error_messages(ctx.exception))
        self.assertIn(fragment, messages)

    def test_no_rosters(self) -> None:
        self.assertInvalid({"rosters": []}, "rosters")

    def test_duplicate_keys(self) -> None:
        self.assertInvalid(_template(_roster(), _roster(name="Again")), "unique")

    def test_bad_key(self) -> None:
        self.assertInvalid(_template(_roster(key="Has Space")), "rosters.0.key")

    def test_zero_capacity(self) -> None:
        self.assertInvalid(_template(_roster(capacity=0)), "rosters.0.capacity")

    def test_unknown_field(self) -> None:
        self.assertInvalid(_template(_roster(colour="red")), "rosters.0.colour")

    def test_gate_without_bounds(self) -> None:
        gate = {"metric": "dota_mmr_verified", "band_size": 500}
        self.assertInvalid(_template(_roster(gates=[gate])), "min or max")

    def test_gate_min_above_max(self) -> None:
        gate = {"metric": "dota_mmr_verified", "min": 5, "max": 4, "band_size": 1}
        self.assertInvalid(_template(_roster(gates=[gate])), "min must not exceed max")

    def test_gate_band_size_positive(self) -> None:
        gate = {"metric": "dota_mmr_verified", "min": 1, "band_size": 0}
        self.assertInvalid(_template(_roster(gates=[gate])), "band_size")

    def test_gate_band_count_not_negative(self) -> None:
        gate = {"metric": "x", "min": 1, "band_size": 1, "band_count": -1}
        self.assertInvalid(_template(_roster(gates=[gate])), "band_count")

    def test_priority_seat_needs_role(self) -> None:
        seat = {"kind": "priority", "count": 1}
        self.assertInvalid(_template(_roster(special_seats=[seat])), "role_id")

    def test_auto_role_only_for_priority(self) -> None:
        seat = {"kind": "reserved", "count": 1, "fill_mode": "auto_role"}
        self.assertInvalid(_template(_roster(special_seats=[seat])), "auto_role")

    def test_held_is_not_a_template_seat(self) -> None:
        seat = {"kind": "held", "count": 1}
        self.assertInvalid(_template(_roster(special_seats=[seat])), "kind")

    def test_seats_over_capacity(self) -> None:
        seats = [{"kind": "reserved", "count": 2}, {"kind": "captain", "count": 2}]
        self.assertInvalid(
            _template(_roster(capacity=3, special_seats=seats)),
            "Special seats (4) exceed capacity (3)",
        )


class ChoiceParityTest(SimpleTestCase):
    """The Django-free Literals mirror the model TextChoices."""

    def test_literals_match_choices(self) -> None:
        pairs = [
            (schemas.TemplateSeatKind, set(SeatKind.values) - {SeatKind.HELD}),
            (schemas.SeatKindValue, set(SeatKind.values)),
            (schemas.SeatFillModeValue, set(SeatFillMode.values)),
            (schemas.PlacementValue, set(RosterPlacement.values)),
            (schemas.MaybePlacementValue, set(MaybePlacement.values)),
            (schemas.MultiRosterFitValue, set(MultiRosterFit.values)),
            (schemas.PreCullPromotionValue, set(PreCullPromotion.values)),
        ]
        for literal, values in pairs:
            with self.subTest(literal=literal):
                self.assertEqual(set(get_args(literal)), values)


class ExporterTest(SimpleTestCase):
    def test_export_schema_runs_isolated(self) -> None:
        script = Path(__file__).resolve().parents[2] / "rosters" / "export_schema.py"
        env = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}
        result = subprocess.run(
            [sys.executable, "-I", str(script)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        defs = json.loads(result.stdout)["schema"]["$defs"]
        self.assertLessEqual(
            {"RosterTemplate", "EventRosterOut", "GateSpec"}, defs.keys()
        )


class RosterViewSchemaTest(SimpleTestCase):
    def test_export_includes_roster_view(self) -> None:
        defs = EventRostersApi.model_json_schema(mode="serialization")["$defs"]
        self.assertLessEqual({"RosterView", "RosterEntry"}, defs.keys())
        entry = defs["RosterEntry"]
        self.assertEqual(set(entry["required"]), set(entry["properties"]))
        seat = defs["RosterSeatView"]
        self.assertLessEqual(
            {"role_id", "role_name", "role_color"}, set(seat["required"])
        )
