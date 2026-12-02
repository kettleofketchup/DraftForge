"""The shared remaining-pool builder matches every live pool path."""

from datetime import date

from django.db import router
from django.test import TestCase

from app.models import CustomUser
from draft.models import Draft
from draft.services.pool import locked_user_ids, remaining_pool_queryset
from draft.services.team_state import build_draft_state, draft_state_queryset
from draft.tests.team_fixtures import TimedDraftFixture
from draft.tests.test_team_history_transitions import HistoryFixtureMixin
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
