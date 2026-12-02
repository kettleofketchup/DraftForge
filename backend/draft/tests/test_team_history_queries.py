"""Draft history reads cost a fixed number of queries per page."""

import json
import re

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import CheckpointKind, Draft, DraftCheckpoint
from draft.services.team_history import capture_draft_checkpoint
from draft.tests.team_fixtures import TimedDraftFixture, count_queries
from tournament.models import Team

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NUMBER = re.compile(r"\d+")

# Live draft binding, run list, one recorded-scope check per distinct scope
# (states share the run's), the page (limit + 1 rows), the run's committed
# pick sequences, the batched states and the batched people.
HISTORY_PAGE_QUERIES: int = 7
# An empty page skips the pick sequences, states and people.
EMPTY_PAGE_QUERIES: int = 4
# Checkpoint with its run, the live draft binding, the scope check, the pick
# sequences, states and people.
CHECKPOINT_DETAIL_QUERIES: int = 6


@override_settings(CACHEOPS_ENABLED=False)
class HistoryQueryBudgetTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()

    def fixture(
        self, prefix: str, *, teams: int, checkpoints: int
    ) -> TimedDraftFixture:
        fx = TimedDraftFixture(timer_enabled=False, prefix=prefix, num_teams=teams)
        draft = Draft.objects.nocache().get(pk=fx.draft.pk)
        for index in range(checkpoints - 1):
            team = Team.objects.get(pk=fx.teams[index % teams].pk)
            team.name = f"{prefix} renamed {index}"
            team.save(update_fields=["name"])
            capture_draft_checkpoint(draft, kind=CheckpointKind.ROSTER_REBUILT)
        self.assertEqual(
            DraftCheckpoint.objects.filter(run_id=draft.active_run_id).count(),
            checkpoints,
        )
        return fx

    def page(self, fx: TimedDraftFixture, **params: object) -> tuple[int, dict]:
        responses: list = []
        queries = count_queries(
            lambda: responses.append(
                self.client.get(f"/api/draft/{fx.draft.pk}/history/", params)
            )
        )
        self.assertEqual(responses[0].status_code, 200, responses[0].content)
        return queries, responses[0].json()

    def test_page_cost_is_flat_across_checkpoints_teams_and_states(self) -> None:
        small = self.fixture("hq2", teams=4, checkpoints=2)
        large = self.fixture("hq25", teams=8, checkpoints=25)
        small_queries, small_body = self.page(small)
        large_queries, large_body = self.page(large)
        self.assertEqual(len(small_body["checkpoints"]), 2)
        self.assertEqual(len(large_body["checkpoints"]), 25)
        self.assertGreater(len(large_body["states"]), len(small_body["states"]))
        self.assertEqual(small_queries, HISTORY_PAGE_QUERIES)
        self.assertEqual(large_queries, HISTORY_PAGE_QUERIES)

    def test_empty_one_and_full_pages_share_the_budget(self) -> None:
        fx = self.fixture("hqp", teams=4, checkpoints=30)
        for params, expected, budget in (
            ({"cursor": 30}, 0, EMPTY_PAGE_QUERIES),
            ({"limit": 1}, 1, HISTORY_PAGE_QUERIES),
            ({"limit": 25}, 25, HISTORY_PAGE_QUERIES),
            ({"limit": 100}, 30, HISTORY_PAGE_QUERIES),
        ):
            with self.subTest(params=params):
                queries, body = self.page(fx, **params)
                self.assertEqual(len(body["checkpoints"]), expected)
                self.assertEqual(queries, budget)

    def test_default_page_is_bounded_to_25(self) -> None:
        fx = self.fixture("hqd", teams=4, checkpoints=30)
        _, body = self.page(fx)
        self.assertEqual(len(body["checkpoints"]), 25)
        self.assertEqual(body["next_cursor"], 25)

    def test_payload_grows_with_the_page_not_the_run(self) -> None:
        small = self.fixture("hqs", teams=4, checkpoints=3)
        large = self.fixture("hql", teams=4, checkpoints=40)
        _, small_body = self.page(small, limit=1)
        _, large_body = self.page(large, limit=1)
        self.assertEqual(len(small_body["states"]), len(large_body["states"]))
        self.assertLess(
            abs(len(json.dumps(small_body)) - len(json.dumps(large_body))), 400
        )

    def test_checkpoint_detail_is_constant(self) -> None:
        small = self.fixture("hqc2", teams=4, checkpoints=2)
        large = self.fixture("hqc8", teams=8, checkpoints=5)
        counts = []
        for fx in (small, large):
            checkpoint = DraftCheckpoint.objects.filter(
                run__draft_identity_id=fx.draft.pk
            ).latest("sequence")
            responses: list = []
            counts.append(
                count_queries(
                    lambda: responses.append(
                        self.client.get(
                            f"/api/draft/{fx.draft.pk}/checkpoints/{checkpoint.pk}/"
                        )
                    )
                )
            )
            self.assertEqual(responses[0].status_code, 200)
        self.assertEqual(counts, [CHECKPOINT_DETAIL_QUERIES] * 2)

    def pool_fixture(self, prefix: str, pool_size: int) -> TimedDraftFixture:
        """Four teams; every checkpoint after the first records ``pool_size`` players."""
        fx = TimedDraftFixture(timer_enabled=False, prefix=prefix)
        draft = Draft.objects.nocache().get(pk=fx.draft.pk)
        remaining = sorted(u.pk for u in draft.users_remaining)
        if pool_size < len(remaining):
            fx.tournament.users.remove(*remaining[pool_size:])
        fx.tournament.users.add(
            *[
                CustomUser.objects.create_user(username=f"{prefix}_x{i}")
                for i in range(pool_size - len(remaining))
            ]
        )
        for index in range(3):
            team = Team.objects.get(pk=fx.teams[index].pk)
            team.name = f"{prefix} renamed {index}"
            team.save(update_fields=["name"])
            capture_draft_checkpoint(draft, kind=CheckpointKind.ROSTER_REBUILT)
        latest = DraftCheckpoint.objects.filter(run_id=draft.active_run_id).latest(
            "sequence"
        )
        self.assertEqual(len(latest.available_pool["players"]), pool_size)
        return fx

    def detail(self, fx: TimedDraftFixture) -> tuple[int, dict]:
        checkpoint = DraftCheckpoint.objects.filter(
            run__draft_identity_id=fx.draft.pk
        ).latest("sequence")
        responses: list = []
        queries = count_queries(
            lambda: responses.append(
                self.client.get(
                    f"/api/draft/{fx.draft.pk}/checkpoints/{checkpoint.pk}/"
                )
            )
        )
        self.assertEqual(responses[0].status_code, 200, responses[0].content)
        return queries, responses[0].json()

    def test_page_and_detail_budgets_hold_for_4_and_40_player_pools(self) -> None:
        for size in (4, 40):
            with self.subTest(pool_size=size):
                fx = self.pool_fixture(f"hqpool{size}", size)
                page_queries, _ = self.page(fx)
                detail_queries, body = self.detail(fx)
                self.assertEqual(page_queries, HISTORY_PAGE_QUERIES)
                self.assertEqual(detail_queries, CHECKPOINT_DETAIL_QUERIES)
                pool = body["checkpoint"]["available_pool"]
                self.assertEqual(len(pool["players"]), size)
                for player in pool["players"]:
                    self.assertIn(str(player["user_id"]), body["people"])

    def test_page_bytes_independent_of_pool_size(self) -> None:
        small = self.pool_fixture("hqb4", 4)
        large = self.pool_fixture("hqb40", 40)
        _, small_body = self.page(small)
        _, large_body = self.page(large)
        self.assertEqual(
            [c["available_pool"]["size"] for c in small_body["checkpoints"][1:]],
            [4, 4, 4],
        )
        self.assertEqual(
            [c["available_pool"]["size"] for c in large_body["checkpoints"][1:]],
            [40, 40, 40],
        )

        def scrub(value: object) -> str:
            text = _UUID.sub("U", json.dumps(value)).replace("hqb40", "hqb4")
            return _NUMBER.sub("0", text)

        def normalised(body: dict) -> dict[str, object]:
            for checkpoint in body["checkpoints"]:
                checkpoint["available_pool"]["size"] = 0
            return {
                key: sorted(scrub(item) for item in value.values())
                if isinstance(value, dict)
                else scrub(value)
                for key, value in body.items()
            }

        self.assertEqual(normalised(small_body), normalised(large_body))
