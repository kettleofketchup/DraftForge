"""Scoped, bounded draft run/checkpoint history reads."""

import uuid

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import Draft, DraftCheckpoint, DraftHistoryRun, DraftRound
from draft.models.history import _CONTEXT_KEYS_V1
from draft.services.team_history import draft_action
from draft.tests.legacy_checkpoints import insert_v1_checkpoint
from draft.tests.team_fixtures import TimedDraftFixture
from league.models import League
from org.models import Organization
from tests.legacy_team_data import legacy_round_choice
from tournament.models import Team, TeamState, Tournament

MMRS: list[int] = [1000, 2000, 3000, 4000]
FORBIDDEN_KEYS: set[str] = {
    "reason",
    "actor",
    "actor_id",
    "override_rules",
    "details",
    "via",
    "email",
}
CHECKPOINT_KEYS: set[str] = {
    "id",
    "run_id",
    "sequence",
    "kind",
    "recorded_at",
    "round_id",
    "pick_number",
    "pick_phase",
    "picker_id",
    "drafting_team_id",
    "choice_id",
    "tie_facts",
    "draft_style",
    "team_states",
    "rounds",
    "previous_checkpoint_id",
    "superseded_checkpoint_id",
    "transition",
    "schema_version",
    "available_pool",
}


def keys_of(value: object) -> set[str]:
    if isinstance(value, dict):
        found = set(value)
        for item in value.values():
            found |= keys_of(item)
        return found
    if isinstance(value, list):
        return set().union(*(keys_of(item) for item in value)) if value else set()
    return set()


@override_settings(CACHEOPS_ENABLED=False)
class HistoryApiCase(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.fx = TimedDraftFixture(
            timer_enabled=False, prefix="hapi", captain_mmrs=MMRS
        )
        self.org_a = self.fx.tournament.league.organization
        self.a_staff = CustomUser.objects.create_user(username="hapi-a-staff")
        self.org_a.staff.add(self.a_staff)
        self.org_b = Organization.objects.create(name="hapi org b")
        self.league_b = League.objects.create(
            name="hapi league b", organization=self.org_b
        )
        self.b_staff = CustomUser.objects.create_user(username="hapi-b-staff")
        self.org_b.staff.add(self.b_staff)

    def pick(self, pick_number: int, player: CustomUser | None = None) -> DraftRound:
        rnd = self.fx.round(pick_number)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.fx.pick(rnd, self.fx.staff, player)
        self.assertEqual(response.status_code, 201, response.data)
        return self.fx.round(pick_number)

    def history(
        self,
        draft_id: int | None = None,
        user: CustomUser | None = None,
        **params: object,
    ) -> object:
        self.client.force_authenticate(user)
        return self.client.get(
            f"/api/draft/{draft_id or self.fx.draft.pk}/history/", params
        )

    def detail(
        self,
        checkpoint_id: object,
        draft_id: int | None = None,
        user: CustomUser | None = None,
    ) -> object:
        self.client.force_authenticate(user)
        return self.client.get(
            f"/api/draft/{draft_id or self.fx.draft.pk}/checkpoints/{checkpoint_id}/"
        )

    def active_run(self) -> DraftHistoryRun:
        run_id = Draft.objects.nocache().get(pk=self.fx.draft.pk).active_run_id
        return DraftHistoryRun.objects.get(pk=run_id)

    def legacy_underway_draft(self) -> Draft:
        Draft.objects.filter(pk=self.fx.draft.pk).delete()
        draft = Draft.objects.create(tournament=self.fx.tournament, draft_style="snake")
        with draft_action():
            draft._build_rounds()
        self.fx.draft = Draft.objects.nocache().get(pk=draft.pk)
        legacy_round_choice(self.fx.round(1), self.fx.players[0])
        Team.objects.get(pk=self.fx.teams[0].pk).members.add(self.fx.players[0])
        return self.fx.draft

    def run_checkpoints(self) -> list[DraftCheckpoint]:
        return list(
            DraftCheckpoint.objects.filter(run=self.active_run()).order_by("sequence")
        )


class HistoryReadTests(HistoryApiCase):
    def test_default_page_returns_active_run_states_and_people(self) -> None:
        player = self.fx.players[0]
        self.pick(1, player)
        initial, picked = self.run_checkpoints()

        response = self.history()
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(
            set(body),
            {"runs", "run_id", "checkpoints", "states", "people", "next_cursor"},
        )
        self.assertEqual(body["run_id"], str(self.active_run().pk))
        self.assertIsNone(body["next_cursor"])
        self.assertEqual(
            [c["id"] for c in body["checkpoints"]], [str(initial.pk), str(picked.pk)]
        )
        first, second = body["checkpoints"]
        self.assertEqual(set(second), CHECKPOINT_KEYS)
        self.assertEqual(second["kind"], "pick_committed")
        self.assertEqual(second["sequence"], 2)
        self.assertEqual(second["choice_id"], player.pk)
        self.assertEqual(second["previous_checkpoint_id"], str(initial.pk))
        self.assertEqual(
            second["team_states"],
            {str(k): v for k, v in picked.team_state_ids().items()},
        )
        expected_states = set(initial.team_state_ids().values()) | set(
            picked.team_state_ids().values()
        )
        self.assertEqual(set(body["states"]), expected_states)
        for state_id, envelope in body["states"].items():
            self.assertEqual(envelope["id"], state_id)
            self.assertEqual(envelope["view_mode"], "pinned")
        self.assertIn(str(player.pk), body["people"])
        self.assertTrue(body["people"][str(player.pk)]["available"])
        [run] = body["runs"]
        self.assertEqual(
            run,
            {
                "id": str(self.active_run().pk),
                "origin": "new_run",
                "draft_style": "snake",
                "recorded_at": run["recorded_at"],
                "latest_sequence": 2,
                "is_active": True,
            },
        )
        self.assertEqual(
            [r["history_availability"] for r in second["rounds"][:2]],
            ["captured", "not_picked"],
        )
        self.assertEqual(first["rounds"][0]["history_availability"], "not_picked")

    def test_responses_exclude_private_metadata(self) -> None:
        self.pick(1)
        body = self.history(user=self.a_staff).json()
        self.assertFalse(keys_of(body) & FORBIDDEN_KEYS)
        checkpoint = body["checkpoints"][-1]["id"]
        detail = self.detail(checkpoint, user=self.a_staff).json()
        self.assertFalse(keys_of(detail) & FORBIDDEN_KEYS)
        self.assertNotIn("immutable", self.history().get("Cache-Control", ""))

    def test_checkpoint_detail_reloads_by_uuid(self) -> None:
        self.pick(1)
        initial, picked = self.run_checkpoints()
        response = self.detail(picked.pk)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(set(body), {"checkpoint", "states", "people"})
        self.assertEqual(body["checkpoint"]["id"], str(picked.pk))
        self.assertEqual(set(body["states"]), set(picked.team_state_ids().values()))
        self.assertIn("no-cache", response["Cache-Control"])

    def test_pagination_is_stable_by_sequence(self) -> None:
        self.pick(1)
        self.pick(2)
        ids = [str(c.pk) for c in self.run_checkpoints()]
        first = self.history(limit=2).json()
        self.assertEqual([c["id"] for c in first["checkpoints"]], ids[:2])
        self.assertEqual(first["next_cursor"], 2)
        second = self.history(limit=2, cursor=first["next_cursor"]).json()
        self.assertEqual([c["id"] for c in second["checkpoints"]], ids[2:])
        self.assertIsNone(second["next_cursor"])
        self.assertEqual(self.history(limit=100).status_code, 200)

    def test_invalid_paging_parameters_are_rejected(self) -> None:
        for params in (
            {"limit": 0},
            {"limit": -1},
            {"limit": "abc"},
            {"limit": "2.5"},
            {"limit": 101},
            {"cursor": -1},
            {"cursor": "x"},
            {"run": "not-a-uuid"},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.history(**params).status_code, 400)

    def test_restart_keeps_old_run_navigable(self) -> None:
        self.pick(1)
        old_run = self.active_run()
        old_ids = [str(c.pk) for c in self.run_checkpoints()]
        self.fx.draft.build_rounds()
        new_run = self.active_run()
        self.assertNotEqual(old_run.pk, new_run.pk)

        body = self.history().json()
        self.assertEqual(body["run_id"], str(new_run.pk))
        self.assertEqual(
            [(r["id"], r["is_active"]) for r in body["runs"]],
            [(str(new_run.pk), True), (str(old_run.pk), False)],
        )
        old = self.history(run=str(old_run.pk)).json()
        self.assertEqual([c["id"] for c in old["checkpoints"]], old_ids)
        self.assertEqual(self.detail(old_ids[-1]).status_code, 200)

    def test_deleted_live_draft_history_stays_readable_by_identity(self) -> None:
        self.pick(1)
        draft_id = self.fx.draft.pk
        ids = [str(c.pk) for c in self.run_checkpoints()]
        Draft.objects.filter(pk=draft_id).delete()
        body = self.history(draft_id).json()
        self.assertEqual([c["id"] for c in body["checkpoints"]], ids)
        self.assertFalse(body["runs"][0]["is_active"])
        self.assertEqual(self.detail(ids[-1], draft_id).status_code, 200)


class HistoryBindingTests(HistoryApiCase):
    def other_draft(self) -> TimedDraftFixture:
        return TimedDraftFixture(timer_enabled=False, prefix="hapi2")

    def test_unknown_draft_is_not_found(self) -> None:
        self.assertEqual(self.history(10_000_000).status_code, 404)
        self.assertEqual(self.detail(uuid.uuid4()).status_code, 404)

    def test_run_and_checkpoint_from_another_draft_are_not_found(self) -> None:
        other = self.other_draft()
        other_run_id = Draft.objects.nocache().get(pk=other.draft.pk).active_run_id
        other_checkpoint = DraftCheckpoint.objects.get(run_id=other_run_id)
        self.assertEqual(self.history(run=str(other_run_id)).status_code, 404)
        self.assertEqual(self.detail(other_checkpoint.pk).status_code, 404)
        self.assertEqual(self.history(run=str(uuid.uuid4())).status_code, 404)

    def test_run_bound_to_another_tournament_is_not_found(self) -> None:
        run = DraftHistoryRun.objects.create(
            draft_identity_id=self.fx.draft.pk,
            tournament_id=self.other_draft().tournament.pk,
            draft_style="snake",
            origin="new_run",
        )
        self.assertEqual(self.history(run=str(run.pk)).status_code, 404)
        ids = [r["id"] for r in self.history().json()["runs"]]
        self.assertNotIn(str(run.pk), ids)


class HistoryScopeTests(HistoryApiCase):
    def move_tournament_to_b(self) -> None:
        tournament = Tournament.objects.get(pk=self.fx.tournament.pk)
        tournament.league = self.league_b
        tournament.save(update_fields=["league"])

    def assert_access(
        self, expected: dict[str, int], draft_id: int | None = None
    ) -> None:
        checkpoint = DraftCheckpoint.objects.filter(
            run__draft_identity_id=draft_id or self.fx.draft.pk
        ).first()
        for label, user in (
            ("public", None),
            ("a_staff", self.a_staff),
            ("b_staff", self.b_staff),
        ):
            with self.subTest(viewer=label):
                self.assertEqual(
                    self.history(draft_id, user).status_code, expected[label]
                )
                self.assertEqual(
                    self.detail(checkpoint.pk, draft_id, user).status_code,
                    expected[label],
                )

    def test_public_reads_while_recorded_scope_matches(self) -> None:
        self.assert_access({"public": 200, "a_staff": 200, "b_staff": 200})

    def test_tournament_moved_to_another_org_is_archival_staff_only(self) -> None:
        self.pick(1)
        self.move_tournament_to_b()
        self.assert_access({"public": 404, "a_staff": 200, "b_staff": 404})

    def test_league_moved_to_another_org_is_archival_staff_only(self) -> None:
        league = League.objects.get(pk=self.fx.tournament.league_id)
        league.organization = self.org_b
        league.save(update_fields=["organization"])
        self.assert_access({"public": 404, "a_staff": 200, "b_staff": 404})

    def test_deleted_tournament_is_archival_staff_only(self) -> None:
        self.pick(1)
        draft_id = self.fx.draft.pk
        Tournament.objects.get(pk=self.fx.tournament.pk).delete()
        self.assert_access(
            {"public": 404, "a_staff": 200, "b_staff": 404}, draft_id=draft_id
        )

    def test_deleted_organization_leaves_site_staff_only(self) -> None:
        self.move_tournament_to_b()
        Organization.objects.get(pk=self.org_a.pk).delete()
        admin = CustomUser.objects.create_user(
            username="hapi-admin", is_staff=True, is_superuser=True
        )
        self.assertEqual(self.history(user=self.a_staff).status_code, 404)
        self.assertEqual(self.history(user=admin).status_code, 200)

    def test_embedded_states_authorize_independently(self) -> None:
        foreign = Tournament.objects.create(
            name="hapi foreign", league=self.league_b, date_played="2026-01-01"
        )
        foreign_team = Team.objects.create(tournament=foreign, name="Foreign")
        foreign_state = TeamState.objects.filter(
            team_identity_id=foreign_team.pk
        ).latest("revision")
        last = self.run_checkpoints()[-1]
        context = {
            **last.context,
            "team_states": {
                **last.context["team_states"],
                str(foreign_team.pk): str(foreign_state.pk),
            },
            "available_pool": {
                **last.context["available_pool"],
                "basis": "at_checkpoint",
            },
        }
        injected = DraftCheckpoint.objects.create(
            run=last.run,
            sequence=last.sequence + 1,
            kind="roster_rebuilt",
            context=context,
        )
        Tournament.objects.filter(pk=foreign.pk).update(league=None)

        public = self.detail(injected.pk).json()
        self.assertIsNone(public["checkpoint"]["team_states"][str(foreign_team.pk)])
        self.assertNotIn(str(foreign_state.pk), public["states"])
        listed = self.history().json()
        self.assertNotIn(str(foreign_state.pk), listed["states"])
        self.assertIsNone(
            listed["checkpoints"][-1]["team_states"][str(foreign_team.pk)]
        )
        b_view = self.detail(injected.pk, user=self.b_staff).json()
        self.assertIn(str(foreign_state.pk), b_view["states"])


class UnavailableHistoryTests(HistoryApiCase):
    def test_pre_capture_round_is_explicitly_unavailable(self) -> None:
        self.legacy_underway_draft()
        self.assertEqual(self.history().status_code, 404)
        self.pick(2, self.fx.players[1])

        body = self.history().json()
        [run] = body["runs"]
        self.assertEqual(run["origin"], "resumed_at_rollout")
        [resumed] = body["checkpoints"]
        rounds = resumed["rounds"]
        self.assertEqual(rounds[0]["history_availability"], "unavailable_pre_capture")
        self.assertEqual(rounds[1]["history_availability"], "captured")
        self.assertEqual(rounds[2]["history_availability"], "not_picked")

    def test_live_rounds_report_checkpoint_and_availability(self) -> None:
        self.legacy_underway_draft()
        picked = self.pick(2, self.fx.players[1])
        self.client.force_authenticate(None)
        body = self.client.get(f"/api/drafts/{self.fx.draft.pk}/").json()
        rounds = {r["pick_number"]: r for r in body["draft_rounds"]}
        self.assertEqual(rounds[1]["history_availability"], "unavailable_pre_capture")
        self.assertIsNone(rounds[1]["committed_checkpoint_id"])
        self.assertEqual(rounds[2]["history_availability"], "captured")
        self.assertEqual(
            rounds[2]["committed_checkpoint_id"], str(picked.committed_checkpoint_id)
        )
        self.assertEqual(rounds[3]["history_availability"], "not_picked")
        self.assertEqual(
            body["history"],
            {
                "active_run_id": str(self.active_run().pk),
                "latest_sequence": 1,
            },
        )


class RecordedPoolApiTests(HistoryApiCase):
    def page_checkpoint(self, checkpoint: DraftCheckpoint) -> dict:
        body = self.history(run=str(checkpoint.run_id)).json()
        [found] = [c for c in body["checkpoints"] if c["id"] == str(checkpoint.pk)]
        return found

    def legacy_checkpoint(self) -> DraftCheckpoint:
        last = self.run_checkpoints()[-1]
        context = {
            key: value for key, value in last.context.items() if key in _CONTEXT_KEYS_V1
        }
        return insert_v1_checkpoint(
            run=last.run,
            sequence=last.sequence + 1,
            kind="roster_rebuilt",
            context={**context, "schema_version": 1},
        )

    def test_page_has_pool_summary_without_players(self) -> None:
        self.pick(1, self.fx.players[0])
        initial, picked = self.run_checkpoints()
        body = self.history().json()
        first, second = body["checkpoints"]
        self.assertEqual(second["schema_version"], 2)
        self.assertEqual(
            second["available_pool"],
            {
                "status": "recorded_summary",
                "basis": "before_pick",
                "size": len(picked.available_pool["players"]),
            },
        )
        self.assertEqual(
            first["available_pool"],
            {
                "status": "recorded_summary",
                "basis": "at_checkpoint",
                "size": len(initial.available_pool["players"]),
            },
        )
        pool_only = {p["user_id"] for p in initial.available_pool["players"]} - {
            self.fx.players[0].pk
        }
        self.assertTrue(pool_only)
        self.assertFalse(pool_only & {int(pk) for pk in body["people"]})

    def test_detail_has_recorded_pool_with_players(self) -> None:
        self.pick(1, self.fx.players[0])
        _, picked = self.run_checkpoints()
        body = self.detail(picked.pk).json()
        pool = picked.available_pool
        self.assertEqual(body["checkpoint"]["schema_version"], 2)
        self.assertEqual(
            body["checkpoint"]["available_pool"],
            {
                "status": "recorded",
                "basis": "before_pick",
                "rating_context": pool["rating_context"],
                "players": pool["players"],
            },
        )
        self.assertIn(
            self.fx.players[0].pk,
            [p["user_id"] for p in body["checkpoint"]["available_pool"]["players"]],
        )

    def test_v1_checkpoint_reports_not_recorded(self) -> None:
        self.pick(1)
        legacy = self.legacy_checkpoint()
        page = self.page_checkpoint(legacy)
        detail = self.detail(legacy.pk).json()["checkpoint"]
        for label, envelope in (("page", page), ("detail", detail)):
            with self.subTest(endpoint=label):
                self.assertEqual(envelope["schema_version"], 1)
                self.assertEqual(envelope["available_pool"], {"status": "not_recorded"})

    def test_detail_hydrates_pool_people_and_deleted_user_unavailable(self) -> None:
        self.pick(1, self.fx.players[0])
        _, picked = self.run_checkpoints()
        pool_ids = [p["user_id"] for p in picked.available_pool["players"]]
        gone = self.fx.players[-1]
        self.assertIn(gone.pk, pool_ids)
        CustomUser.objects.filter(pk=gone.pk).delete()

        people = self.detail(picked.pk).json()["people"]
        for pk in pool_ids:
            self.assertIn(str(pk), people)
        self.assertEqual(people[str(gone.pk)], {"pk": gone.pk, "available": False})
        self.assertTrue(people[str(self.fx.players[1].pk)]["available"])
        self.assertEqual(
            people[str(self.fx.players[1].pk)]["username"],
            self.fx.players[1].username,
        )

    def committed(self, checkpoint: DraftCheckpoint, pick_number: int) -> object:
        [row] = [
            r
            for r in self.page_checkpoint(checkpoint)["rounds"]
            if r["pick_number"] == pick_number
        ]
        return row["committed_checkpoint_id"]

    def test_committed_checkpoint_id_per_round(self) -> None:
        with self.subTest(case="pick links its own checkpoint"):
            self.pick(1, self.fx.players[0])
            initial, picked = self.run_checkpoints()
            self.assertIsNone(self.committed(initial, 1))
            self.assertEqual(self.committed(picked, 1), str(picked.pk))
            self.assertIsNone(self.committed(picked, 2))

        with self.subTest(case="pick then undo links nothing"):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.fx.undo(self.fx.staff)
            self.assertEqual(response.status_code, 200, response.data)
            undone = self.run_checkpoints()[-1]
            self.assertIsNone(self.committed(undone, 1))
            self.assertEqual(self.committed(picked, 1), str(picked.pk))

        with self.subTest(case="test_repick_links_new_checkpoint"):
            self.pick(1, self.fx.players[1])
            repicked = self.run_checkpoints()[-1]
            self.assertEqual(repicked.choice_id, self.fx.players[1].pk)
            self.assertEqual(self.committed(repicked, 1), str(repicked.pk))
            self.assertEqual(self.committed(picked, 1), str(picked.pk))
            self.assertIsNone(self.committed(undone, 1))

        with self.subTest(case="non-active run resolves"):
            old_run = self.active_run()
            self.fx.draft.build_rounds()
            self.assertNotEqual(self.active_run().pk, old_run.pk)
            self.assertEqual(self.committed(repicked, 1), str(repicked.pk))

    def test_pre_capture_round_has_no_committed_checkpoint(self) -> None:
        self.legacy_underway_draft()
        self.pick(2, self.fx.players[1])
        [resumed] = self.history().json()["checkpoints"]
        rounds = {r["pick_number"]: r for r in resumed["rounds"]}
        self.assertIsNone(rounds[1]["committed_checkpoint_id"])
        self.assertEqual(rounds[1]["history_availability"], "unavailable_pre_capture")
        self.assertEqual(resumed["kind"], "pick_committed")
        self.assertEqual(rounds[2]["committed_checkpoint_id"], resumed["id"])

    def test_out_of_scope_user_cannot_see_pool(self) -> None:
        self.pick(1)
        picked = self.run_checkpoints()[-1]
        tournament = Tournament.objects.get(pk=self.fx.tournament.pk)
        tournament.league = self.league_b
        tournament.save(update_fields=["league"])
        for label, user in (("public", None), ("b_staff", self.b_staff)):
            with self.subTest(viewer=label):
                self.assertEqual(self.history(user=user).status_code, 404)
                self.assertEqual(self.detail(picked.pk, user=user).status_code, 404)
        allowed = self.detail(picked.pk, user=self.a_staff).json()
        self.assertEqual(allowed["checkpoint"]["available_pool"]["status"], "recorded")
