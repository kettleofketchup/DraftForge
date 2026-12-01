from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from app.models import CustomUser
from draft.models import DraftTeam, HeroDraft, HeroDraftRound
from draft.rules import DOTA_RULES, DraftRules, get_draft_rules
from draft.services import hero, heroes
from tournament.models import Game, Team, Tournament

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


class RuleDrivenRoundTests(TestCase):
    def setUp(self) -> None:
        tournament = Tournament.objects.create(
            name="Rule-driven rounds", date_played=timezone.now()
        )
        captains = [
            CustomUser.objects.create_user(username=f"rules_cap{i}", password="x")
            for i in range(2)
        ]
        teams = [
            Team.objects.create(
                tournament=tournament, name=f"Rules team {i}", captain=captain
            )
            for i, captain in enumerate(captains)
        ]
        game = Game.objects.create(
            tournament=tournament, radiant_team=teams[0], dire_team=teams[1]
        )
        self.draft: HeroDraft = HeroDraft.objects.create(game=game, grace_time_ms=4321)
        self.first: DraftTeam = DraftTeam.objects.create(
            draft=self.draft, tournament_team=teams[0], is_first_pick=True
        )
        self.second: DraftTeam = DraftTeam.objects.create(
            draft=self.draft, tournament_team=teams[1], is_first_pick=False
        )

    def test_builds_non_dota_length_ownership_and_grace(self) -> None:
        rules = DraftRules(
            hero_ids=(91, 7, 1, 33),
            sequence=((False, "ban"), (True, "pick"), (False, "pick")),
        )
        with patch("draft.services.hero.get_draft_rules", return_value=rules):
            hero.build_draft_rounds(self.draft, self.first, self.second)

        self.assertEqual(
            list(
                self.draft.rounds.order_by("round_number").values_list(
                    "round_number",
                    "draft_team_id",
                    "action_type",
                    "state",
                    "grace_time_ms",
                )
            ),
            [
                (1, self.second.id, "ban", "planned", 4321),
                (2, self.first.id, "pick", "planned", 4321),
                (3, self.second.id, "pick", "planned", 4321),
            ],
        )

    def test_builds_every_shipped_dota_round(self) -> None:
        hero.build_draft_rounds(self.draft, self.first, self.second)

        self.assertEqual(
            list(
                self.draft.rounds.order_by("round_number").values_list(
                    "round_number",
                    "draft_team_id",
                    "action_type",
                    "state",
                    "grace_time_ms",
                )
            ),
            [
                (
                    number,
                    self.first.id if is_first else self.second.id,
                    action,
                    "planned",
                    4321,
                )
                for number, (is_first, action) in enumerate(SHIPPED_SEQUENCE, start=1)
            ],
        )


class RuleAvailabilityTests(TestCase):
    def setUp(self) -> None:
        tournament = Tournament.objects.create(
            name="Rule availability", date_played=timezone.now()
        )
        game = Game.objects.create(tournament=tournament)
        self.draft: HeroDraft = HeroDraft.objects.create(game=game)
        team = Team.objects.create(tournament=tournament, name="Availability team")
        draft_team = DraftTeam.objects.create(draft=self.draft, tournament_team=team)
        HeroDraftRound.objects.bulk_create(
            [
                HeroDraftRound(
                    draft=self.draft,
                    draft_team=draft_team,
                    round_number=number,
                    action_type=action,
                    hero_id=hero_id,
                )
                for number, (action, hero_id) in enumerate(
                    (("pick", 7), ("ban", None), ("ban", 2), ("pick", 9999)),
                    start=1,
                )
            ]
        )

    def test_excludes_used_ids_preserving_catalog_order(self) -> None:
        rules = DraftRules(hero_ids=(91, 7, 1, 33), sequence=())
        with patch("draft.services.heroes.get_draft_rules", return_value=rules):
            self.assertEqual(heroes.get_available_heroes(self.draft), [91, 1, 33])

    def test_dota_availability_matches_shipped_catalog_minus_used_rounds(self) -> None:
        self.assertEqual(
            heroes.get_available_heroes(self.draft),
            [hero_id for hero_id in SHIPPED_HERO_IDS if hero_id not in {7, 2, 9999}],
        )
        self.assertIs(hero.get_available_heroes, heroes.get_available_heroes)
        self.assertIs(hero.ALL_HERO_IDS, heroes.ALL_HERO_IDS)

    def test_availability_retains_single_nonnull_id_projection(self) -> None:
        with CaptureQueriesContext(connection) as queries:
            heroes.get_available_heroes(self.draft)

        self.assertEqual(len(queries), 1)
        sql = queries[0]["sql"]
        self.assertIn('SELECT "app_herodraftround"."hero_id"', sql)
        self.assertIn('NOT ("app_herodraftround"."hero_id" IS NULL)', sql)
        self.assertIn('"app_herodraftround"."draft_id"', sql)
        self.assertIn('ORDER BY "app_herodraftround"."round_number" ASC', sql)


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
