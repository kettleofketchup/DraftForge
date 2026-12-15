"""The shared remaining-pool builder matches every live pool path."""

import itertools
from datetime import date, timedelta
from unittest.mock import patch

from django.db import router, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import Draft, DraftCheckpoint, DraftHistoryRun, DraftRound
from draft.models.history import PoolBasis
from draft.services.pool import locked_user_ids, remaining_pool_queryset
from draft.services.shuffle import get_team_total_mmr
from draft.services.team_history import commit_draft_pick, draft_action
from draft.services.team_state import build_draft_state, draft_state_queryset
from draft.services.team_timeout import skip_turn
from draft.tests.team_fixtures import TimedDraftFixture
from draft.tests.test_team_history_transitions import (
    HistoryFixtureMixin,
    checkpoints,
    payload,
)
from events.models import Event
from org.models import GameType, Organization, OrgUser, OrgUserGameMmr
from tests.legacy_team_data import legacy_round_choice
from tests.populate.utils import ensure_org_user
from tournament.models import Team, Tournament
from tournament.serializers.draft import users_remaining_pks

MMRS: list[int] = [1000, 2000, 3000, 4000]
STYLES: tuple[str, ...] = ("snake", "normal", "shuffle")


def db() -> str:
    return router.db_for_read(CustomUser)


def builder_ids(draft: Draft) -> set[int]:
    draft = Draft.objects.nocache().get(pk=draft.pk)
    picked = draft.draft_rounds.filter(choice__isnull=False).values_list(
        "choice_id", flat=True
    )
    captains = Team.objects.nocache().filter(
        tournament_id=draft.tournament_id, captain__isnull=False
    )
    return set(
        remaining_pool_queryset(
            draft.tournament_id,
            using=db(),
            picked_ids=list(picked),
            captain_ids=list(captains.values_list("captain_id", flat=True)),
        ).values_list("pk", flat=True)
    )


def live_ids(draft: Draft) -> tuple[set[int], set[int]]:
    state = build_draft_state(draft.pk, fresh=True)
    prefetched = draft_state_queryset(fresh=True).get(pk=draft.pk)
    return set(state["users_remaining"]), set(users_remaining_pks(prefetched))


class RemainingPoolQuerysetTests(HistoryFixtureMixin, TestCase):
    def make_style(self, style: str) -> TimedDraftFixture:
        fx = self.make(style=style, captain_mmrs=MMRS, prefix=f"pool{style}")
        with self.captureOnCommitCallbacks(execute=True):
            fx.start()
        return fx

    def test_matches_users_remaining_for_snake_normal_shuffle(self) -> None:
        for style in STYLES:
            with self.subTest(style=style):
                fx = self.make_style(style)
                draft = Draft.objects.nocache().get(pk=fx.draft.pk)
                expected = {u.pk for u in draft.users_remaining}
                self.assertTrue(expected)
                self.assertEqual(builder_ids(fx.draft), expected)

    def test_matches_prefetched_live_list_for_snake_normal_shuffle(self) -> None:
        for style in STYLES:
            with self.subTest(style=style):
                fx = self.make_style(style)
                before = builder_ids(fx.draft)
                state_ids, prefetched_ids = live_ids(fx.draft)
                self.assertEqual(before, state_ids)
                self.assertEqual(before, prefetched_ids)

                picked = fx.players[0]
                self.pick(1, picked)
                after = builder_ids(fx.draft)
                self.assertNotIn(picked.pk, after)
                self.assertEqual(after, before - {picked.pk})
                state_ids, prefetched_ids = live_ids(fx.draft)
                self.assertEqual(after, state_ids)
                self.assertEqual(after, prefetched_ids)


class ExclusionCategoryTests(TestCase):
    def setUp(self) -> None:
        self.tournament = Tournament.objects.create(
            name="pool exclusions", date_played=date.today()
        )
        names = [
            "captain",
            "member",
            "dropin",
            "left",
            "picked",
            "lockless",
            "orphan_member",
            "departed_captain",
            "departed_member",
            "free",
        ]
        self.u = {
            name: CustomUser.objects.create_user(username=f"px_{name}", password="x")
            for name in names
        }
        self.outside_captain = CustomUser.objects.create_user(
            username="px_outside", password="x"
        )
        self.tournament.users.set(self.u.values())
        team = Team.objects.create(
            tournament=self.tournament, name="Eligible", captain=self.u["captain"]
        )
        team.members.add(self.u["captain"], self.u["member"])
        team.dropin_members.add(self.u["dropin"])
        team.left_members.add(self.u["left"])
        captainless = Team.objects.create(tournament=self.tournament, name="NoCap")
        captainless.members.add(self.u["orphan_member"])
        departed = Team.objects.create(
            tournament=self.tournament,
            name="Departed",
            captain=self.u["departed_captain"],
        )
        departed.members.add(self.u["departed_member"])
        self.tournament.users.remove(self.u["departed_captain"])
        outside = Team.objects.create(
            tournament=self.tournament, name="Outside", captain=self.outside_captain
        )
        outside.members.add(self.u["lockless"])

    def test_excludes_captains_members_dropins_left_and_locked_teams(self) -> None:
        captain_ids = Team.objects.nocache().filter(
            tournament=self.tournament, captain__isnull=False
        )
        result = set(
            remaining_pool_queryset(
                self.tournament.pk,
                using=db(),
                picked_ids=[self.u["picked"].pk],
                captain_ids=list(captain_ids.values_list("captain_id", flat=True)),
            ).values_list("pk", flat=True)
        )
        self.assertEqual(result, {self.u["free"].pk})

    def test_locked_user_ids_matches_tournament_rule(self) -> None:
        expected = set(
            self.tournament.draft_locked_user_ids().values_list("pk", flat=True)
        )
        self.assertEqual(
            {
                self.u["orphan_member"].pk,
                self.u["departed_member"].pk,
                self.u["lockless"].pk,
            },
            expected,
        )
        self.assertEqual(
            set(
                locked_user_ids(self.tournament.pk, using=db()).values_list(
                    "pk", flat=True
                )
            ),
            expected,
        )

    def test_builder_does_not_load_tournament(self) -> None:
        draft = Draft.objects.create(tournament=self.tournament, draft_style="snake")

        def evaluate(d: Draft) -> list[int]:
            return list(
                remaining_pool_queryset(
                    d.tournament_id, using=db(), picked_ids=[], captain_ids=[]
                ).values_list("pk", flat=True)
            )

        fresh = Draft.objects.nocache().get(pk=draft.pk)
        with self.assertNumQueries(1):
            cold = evaluate(fresh)
        self.assertFalse(Draft.tournament.is_cached(fresh))
        loaded = Draft.objects.nocache().select_related("tournament").get(pk=draft.pk)
        with self.assertNumQueries(1):
            warm = evaluate(loaded)
        self.assertEqual(cold, warm)


def pool_ids(checkpoint: DraftCheckpoint) -> set[int]:
    return {row["user_id"] for row in checkpoint.available_pool["players"]}


def pool_mmrs(checkpoint: DraftCheckpoint) -> dict[int, int]:
    return {
        row["user_id"]: row["draft_mmr"] for row in checkpoint.available_pool["players"]
    }


class PoolCaptureTests(HistoryFixtureMixin, TestCase):
    def test_initialized_pool_equals_users_remaining(self) -> None:
        for style in STYLES:
            with self.subTest(style=style):
                fx = self.make(style=style, captain_mmrs=MMRS, prefix=f"pc{style}")
                [initial] = checkpoints(fx.draft)
                draft = Draft.objects.nocache().get(pk=fx.draft.pk)
                self.assertEqual(initial.schema_version, 2)
                self.assertEqual(initial.available_pool["basis"], "at_checkpoint")
                self.assertEqual(
                    pool_ids(initial), {u.pk for u in draft.users_remaining}
                )
                ids = [row["user_id"] for row in initial.available_pool["players"]]
                self.assertEqual(ids, sorted(ids))

    def test_pick_pool_is_remaining_plus_choice_before_pick(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        org = fx.tournament.league.organization
        player = fx.players[0]
        ensure_org_user(player, org, mmr=2500)
        before = pool_ids(checkpoints(fx.draft)[-1])
        self.pick(1, player)
        picked = checkpoints(fx.draft)[-1]
        self.assertEqual(picked.available_pool["basis"], "before_pick")
        self.assertEqual(pool_ids(picked), before)
        self.assertEqual(pool_mmrs(picked)[player.pk], 2500)
        draft = Draft.objects.nocache().get(pk=fx.draft.pk)
        self.assertEqual(
            pool_ids(picked) - {player.pk}, {u.pk for u in draft.users_remaining}
        )

    def test_ratings_are_frozen_at_capture(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        org = fx.tournament.league.organization
        watched = fx.players[-1]
        ensure_org_user(watched, org, mmr=1500)
        self.pick(1, fx.players[0])
        first = checkpoints(fx.draft)[-1]
        ensure_org_user(watched, org, mmr=3300)
        self.pick(2, fx.players[1])
        second = checkpoints(fx.draft)[-1]
        self.assertEqual(pool_mmrs(first)[watched.pk], 1500)
        self.assertEqual(pool_mmrs(second)[watched.pk], 3300)
        first.refresh_from_db()
        self.assertEqual(pool_mmrs(first)[watched.pk], 1500)

    def test_pool_rating_context_equals_team_states(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        self.pick(1)
        for checkpoint in checkpoints(fx.draft):
            context = checkpoint.available_pool["rating_context"]
            self.assertEqual(
                context["organization_id"], fx.tournament.league.organization_id
            )
            self.assertEqual(context["league_id"], fx.tournament.league_id)
            for team in fx.teams:
                self.assertEqual(payload(checkpoint, team)["rating_context"], context)

    def test_leagueless_pool_records_null_org_and_zero(self) -> None:
        fx = self.make()
        self.pick(1)
        for checkpoint in checkpoints(fx.draft):
            pool = checkpoint.available_pool
            self.assertIsNone(pool["rating_context"]["organization_id"])
            self.assertIsNone(pool["rating_context"]["league_id"])
            self.assertTrue(pool["players"])
            self.assertTrue(all(row["draft_mmr"] == 0 for row in pool["players"]))

    def test_event_spawned_leagueless_pool_uses_event_org(self) -> None:
        fx = self.make()
        org = Organization.objects.create(name="pc event org")
        Event.objects.create(
            organization=org,
            name="pc event",
            scheduled_at=timezone.now(),
            created_by=fx.staff,
            tournament=fx.tournament,
        )
        for player in fx.players:
            ensure_org_user(player, org, mmr=2800)
        fx.draft.build_rounds()
        [initial] = checkpoints(fx.draft)
        run = DraftHistoryRun.objects.get(pk=initial.run_id)
        self.assertEqual(run.organization_id, org.pk)
        pool = initial.available_pool
        self.assertEqual(pool["rating_context"]["organization_id"], org.pk)
        self.assertIsNone(pool["rating_context"]["league_id"])
        self.assertTrue(pool["players"])
        self.assertTrue(all(row["draft_mmr"] == 2800 for row in pool["players"]))

    def test_event_spawned_leagueless_record_matches_shuffle_ordering(self) -> None:
        fx = self.make(style="shuffle", prefix="pcshuf")
        org = Organization.objects.create(name="pc shuffle event org")
        Event.objects.create(
            organization=org,
            name="pc shuffle event",
            scheduled_at=timezone.now(),
            created_by=fx.staff,
            tournament=fx.tournament,
        )
        for rating, person in enumerate([*fx.captains, *fx.players], start=1):
            ensure_org_user(person, org, mmr=1000 + rating * 100)
        fx.draft.build_rounds()
        self.pick(1)
        recorded = checkpoints(fx.draft)
        self.assertGreaterEqual(len(recorded), 2)
        for checkpoint in recorded:
            context = checkpoint.available_pool["rating_context"]
            self.assertEqual(context["organization_id"], org.pk)
            self.assertIsNone(context["league_id"])
            self.assertTrue(
                all(
                    row["draft_mmr"] > 0 for row in checkpoint.available_pool["players"]
                )
            )
            for team in fx.teams:
                state = payload(checkpoint, team)
                self.assertEqual(state["rating_context"], context)
        latest = recorded[-1]
        for team in fx.teams:
            live = Team.objects.nocache().get(pk=team.pk)
            total = payload(latest, team)["total_draft_mmr"]
            self.assertGreater(total, 0)
            self.assertEqual(total, get_team_total_mmr(live))

    def test_negative_rating_available_player_does_not_block_pick(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        org = fx.tournament.league.organization
        negative = fx.players[-1]
        org_user = OrgUser.objects.create(user=negative, organization=org)
        OrgUserGameMmr.objects.create(
            org_user=org_user, game_type=GameType.DOTA2, mmr=-250
        )
        self.pick(1, fx.players[0])
        picked = checkpoints(fx.draft)[-1]
        self.assertEqual(picked.choice_id, fx.players[0].pk)
        self.assertEqual(pool_mmrs(picked)[negative.pk], -250)


class CapturePathTests(HistoryFixtureMixin, TestCase):
    def remaining_ids(self, fx: TimedDraftFixture) -> set[int]:
        return {
            u.pk for u in Draft.objects.nocache().get(pk=fx.draft.pk).users_remaining
        }

    def assert_v2_pool(
        self, fx: TimedDraftFixture, checkpoint: DraftCheckpoint, kind: str
    ) -> None:
        self.assertEqual(checkpoint.kind, kind)
        self.assertEqual(checkpoint.schema_version, 2)
        pool = checkpoint.available_pool
        self.assertIsNotNone(pool)
        expected = self.remaining_ids(fx)
        if kind == "pick_committed":
            self.assertEqual(pool["basis"], PoolBasis.BEFORE_PICK)
            expected |= {checkpoint.choice_id}
        else:
            self.assertEqual(pool["basis"], PoolBasis.AT_CHECKPOINT)
        self.assertTrue(expected)
        self.assertEqual(pool_ids(checkpoint), expected)

    def api(self, fx: TimedDraftFixture, url: str) -> None:
        client = APIClient()
        client.force_authenticate(fx.staff)
        response = client.post(url, {"tournament_pk": fx.tournament.pk}, format="json")
        self.assertEqual(response.status_code, 201, response.content)

    def locked_pick(self, fx: TimedDraftFixture) -> None:
        self.pick(1, fx.players[0])

    def draft_pick(self, fx: TimedDraftFixture) -> None:
        commit_draft_pick(fx.round(1).pk, fx.players[0].pk)

    def undo(self, fx: TimedDraftFixture) -> None:
        self.pick(1, fx.players[0])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)

    def timeout(self, fx: TimedDraftFixture) -> None:
        fx.start()
        rnd = fx.round(1)
        DraftRound.objects.filter(pk=rnd.pk).update(
            started_at=timezone.now() - timedelta(minutes=5),
            timed_out_at=timezone.now(),
        )
        draft = Draft.objects.nocache().get(pk=fx.draft.pk)
        with transaction.atomic(), self.captureOnCommitCallbacks(execute=True):
            self.assertIsNotNone(
                skip_turn(draft, DraftRound.objects.nocache().get(pk=rnd.pk))
            )

    def rebuild(self, fx: TimedDraftFixture) -> None:
        self.pick(1, fx.players[0])
        self.api(fx, "/api/tournaments/draft-rebuild")

    def rollout(self, fx: TimedDraftFixture) -> None:
        Draft.objects.filter(pk=fx.draft.pk).delete()
        draft = Draft.objects.create(tournament=fx.tournament, draft_style="snake")
        with draft_action():
            draft._build_rounds()
        fx.draft = Draft.objects.nocache().get(pk=draft.pk)
        legacy_round_choice(fx.round(1), fx.players[0])
        Team.objects.get(pk=fx.teams[0].pk).members.add(fx.players[0])
        self.pick(2, fx.players[1])
        run_id = Draft.objects.nocache().get(pk=draft.pk).active_run_id
        self.assertEqual(
            DraftHistoryRun.objects.get(pk=run_id).origin, "resumed_at_rollout"
        )

    def restart(self, fx: TimedDraftFixture) -> None:
        self.pick(1, fx.players[0])
        self.api(fx, "/api/tournaments/init-draft")

    def test_every_capture_path_writes_v2_with_a_pool(self) -> None:
        paths = [
            ("build_rounds", lambda fx: fx.draft.build_rounds(), "initialized", False),
            ("commit_locked_pick", self.locked_pick, "pick_committed", False),
            ("commit_draft_pick", self.draft_pick, "pick_committed", False),
            ("undo", self.undo, "pick_undone", False),
            ("timeout", self.timeout, "pick_skipped", True),
            ("rebuild", self.rebuild, "roster_rebuilt", False),
            ("rollout", self.rollout, "pick_committed", False),
            ("restart", self.restart, "initialized", False),
        ]
        for name, action, kind, timed in paths:
            with self.subTest(path=name):
                fx = self.make(
                    captain_mmrs=MMRS, timer_enabled=timed, prefix=f"cp{name}"
                )
                for player in fx.players:
                    ensure_org_user(player, fx.tournament.league.organization, mmr=1700)
                action(fx)
                newest = checkpoints(fx.draft)[-1]
                self.assert_v2_pool(fx, newest, kind)
                self.assertTrue(
                    all(
                        r["draft_mmr"] == 1700 for r in newest.available_pool["players"]
                    )
                )

    def test_undo_pool_contains_returned_player(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        returned = fx.players[0]
        self.pick(1, returned)
        picked = checkpoints(fx.draft)[-1]
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)
        undone = checkpoints(fx.draft)[-1]
        self.assertEqual(undone.kind, "pick_undone")
        self.assertEqual(undone.available_pool["basis"], PoolBasis.AT_CHECKPOINT)
        self.assertIn(returned.pk, pool_ids(undone))
        self.assertEqual(pool_ids(undone), pool_ids(picked))
        self.assertEqual(pool_ids(undone), self.remaining_ids(fx))

    def test_shuffle_tie_checkpoint_has_pool_independent_of_next_captain(
        self,
    ) -> None:
        recorded: list[tuple[int, set[int]]] = []
        for prefix, rolls in (("tiea", [6, 1]), ("tieb", [1, 6])):
            fx = self.make(
                style="shuffle", captain_mmrs=[1000, 2000, 2000, 3000], prefix=prefix
            )
            ensure_org_user(fx.players[0], fx.tournament.league.organization, mmr=2500)
            with patch("random.randint", side_effect=itertools.cycle(rolls)):
                self.pick(1, fx.players[0])
            picked = checkpoints(fx.draft)[-1]
            nxt = picked.context["rounds"][1]
            self.assertTrue(nxt["was_tie"])
            self.assertEqual(picked.available_pool["basis"], PoolBasis.BEFORE_PICK)
            self.assertEqual(
                pool_ids(picked) - {fx.players[0].pk}, self.remaining_ids(fx)
            )
            index = {u.pk: i for i, u in enumerate(fx.players)}
            team_index = [t.pk for t in fx.teams].index(nxt["team_id"])
            recorded.append((team_index, {index[pk] for pk in pool_ids(picked)}))
        (first_team, first_pool), (second_team, second_pool) = recorded
        self.assertNotEqual(first_team, second_team)
        self.assertEqual(first_pool, second_pool)
