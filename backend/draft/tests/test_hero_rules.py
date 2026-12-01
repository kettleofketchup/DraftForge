from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path

from django.test import SimpleTestCase

from draft.models import HeroDraft
from draft.rules import DOTA_RULES, DraftRules, get_draft_rules
from draft.services import hero, heroes
from tournament.models import Game, Tournament

SHIPPED_HERO_IDS = (
    1,
    2,
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    14,
    15,
    16,
    17,
    18,
    19,
    20,
    21,
    22,
    23,
    25,
    26,
    27,
    28,
    29,
    30,
    31,
    32,
    33,
    34,
    35,
    36,
    37,
    38,
    39,
    40,
    41,
    42,
    43,
    44,
    45,
    46,
    47,
    48,
    49,
    50,
    51,
    52,
    53,
    54,
    55,
    56,
    57,
    58,
    59,
    60,
    61,
    62,
    63,
    64,
    65,
    66,
    67,
    68,
    69,
    70,
    71,
    72,
    73,
    74,
    75,
    76,
    77,
    78,
    79,
    80,
    81,
    82,
    83,
    84,
    85,
    86,
    87,
    88,
    89,
    90,
    91,
    92,
    93,
    94,
    95,
    96,
    97,
    98,
    99,
    100,
    101,
    102,
    103,
    104,
    105,
    106,
    107,
    108,
    109,
    110,
    111,
    112,
    113,
    114,
    119,
    120,
    121,
    123,
    126,
    128,
    129,
    131,
    135,
    136,
    137,
    138,
    145,
    155,
)
SHIPPED_SEQUENCE = (
    (True, "ban"),
    (True, "ban"),
    (False, "ban"),
    (False, "ban"),
    (True, "ban"),
    (False, "ban"),
    (False, "ban"),
    (True, "pick"),
    (False, "pick"),
    (True, "ban"),
    (True, "ban"),
    (False, "ban"),
    (False, "pick"),
    (True, "pick"),
    (True, "pick"),
    (False, "pick"),
    (False, "pick"),
    (True, "pick"),
    (True, "ban"),
    (False, "ban"),
    (True, "ban"),
    (False, "ban"),
    (True, "pick"),
    (False, "pick"),
)


class ShippedDotaRulesTests(SimpleTestCase):
    def test_exact_shipped_catalog(self) -> None:
        self.assertIsInstance(DOTA_RULES, DraftRules)
        self.assertEqual(DOTA_RULES.hero_ids, SHIPPED_HERO_IDS)
        self.assertEqual(len(set(DOTA_RULES.hero_ids)), len(DOTA_RULES.hero_ids))
        self.assertTrue(all(hero_id > 0 for hero_id in DOTA_RULES.hero_ids))

    def test_exact_shipped_sequence_and_legacy_mapping(self) -> None:
        self.assertEqual(DOTA_RULES.sequence, SHIPPED_SEQUENCE)
        self.assertEqual(
            hero.CAPTAINS_MODE_SEQUENCE,
            dict(enumerate(SHIPPED_SEQUENCE, start=1)),
        )
        self.assertEqual(list(hero.CAPTAINS_MODE_SEQUENCE), list(range(1, 25)))
        self.assertEqual(sum(action == "ban" for _, action in DOTA_RULES.sequence), 14)
        self.assertEqual(sum(action == "pick" for _, action in DOTA_RULES.sequence), 10)
        self.assertEqual({first for first, _ in DOTA_RULES.sequence}, {True, False})
        self.assertEqual({action for _, action in DOTA_RULES.sequence}, {"pick", "ban"})

    def test_resolver_preserves_dota_rules_even_for_other_games(self) -> None:
        game_field = Tournament._meta.get_field("game_type")
        for game_type, _ in game_field.choices:
            with self.subTest(game_type=game_type):
                tournament = Tournament(game_type=game_type)
                draft = HeroDraft(game=Game(tournament=tournament))
                self.assertIs(get_draft_rules(draft), DOTA_RULES)
        self.assertIs(get_draft_rules(HeroDraft()), DOTA_RULES)

    def test_rules_are_frozen(self) -> None:
        for field, value in (("hero_ids", (9,)), ("sequence", ((False, "pick"),))):
            with self.subTest(field=field), self.assertRaises(FrozenInstanceError):
                setattr(DOTA_RULES, field, value)
        self.assertIsInstance(DOTA_RULES.hero_ids, tuple)
        self.assertIsInstance(DOTA_RULES.sequence, tuple)
        self.assertTrue(all(isinstance(step, tuple) for step in DOTA_RULES.sequence))

    def test_legacy_exports_retain_identity(self) -> None:
        self.assertIs(heroes.ALL_HERO_IDS, DOTA_RULES.hero_ids)
        self.assertIs(hero.ALL_HERO_IDS, heroes.ALL_HERO_IDS)
        self.assertIs(hero.get_available_heroes, heroes.get_available_heroes)

    def test_rules_runtime_imports_are_leaf_dependencies(self) -> None:
        rules_dir = Path(__file__).resolve().parents[1] / "rules"
        allowed = {
            "__future__",
            "dataclasses",
            "typing",
            "types",
            "dota",
            "draft.rules.types",
            "draft.rules.dota",
        }

        def check_runtime(nodes: list[ast.stmt], path: Path) -> None:
            for node in nodes:
                if isinstance(node, ast.If) and (
                    isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
                ):
                    check_runtime(node.orelse, path)
                    continue
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name, allowed, (path.name, alias.name))
                elif isinstance(node, ast.ImportFrom):
                    self.assertIn(node.module, allowed, (path.name, node.module))
                for _, value in ast.iter_fields(node):
                    if isinstance(value, list):
                        check_runtime(
                            [child for child in value if isinstance(child, ast.stmt)],
                            path,
                        )

        for path in rules_dir.glob("*.py"):
            with self.subTest(module=path.name):
                check_runtime(ast.parse(path.read_text()).body, path)
