import uuid

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League
from org.models import Organization
from tournament.models import Game, GameLineupRevision
from tournament.models.team_log import TeamLogVia
from tournament.services.game_lineup import correct_game_lineup, lock_game_lineup
from tournament.services.team_management import rename
from tournament.tests.game_lineup_fixtures import LineupFixture
from tournament.views.game_lineup import encode_cursor


@override_settings(CACHEOPS_ENABLED=False)
class GameLineupHistoryTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("glh")
        self.game = self.fx.game()
        self.client = APIClient()
        self.a_staff = CustomUser.objects.create_user(username="glh-a-staff")
        self.fx.org.staff.add(self.a_staff)
        self.org_b = Organization.objects.create(name="glh B")
        self.league_b = League.objects.create(
            name="glh B league", organization=self.org_b
        )
        self.b_staff = CustomUser.objects.create_user(username="glh-b-staff")
        self.org_b.staff.add(self.b_staff)
        self.v1 = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.a_staff.pk
        )
        self.v1_states = (self.v1.radiant_state_id, self.v1.dire_state_id)
        rename(self.fx.teams[0], "Renamed", actor=self.fx.staff, via=TeamLogVia.WEB)
        self.fx.teams[0].members.remove(self.fx.members[0])
        self.v2 = correct_game_lineup(
            self.game.pk,
            expected_version=1,
            actor_id=self.a_staff.pk,
            reason="Roster changed before start",
        )

    def get(self, path: str, user: CustomUser | None = None) -> object:
        self.client.force_authenticate(user)
        return self.client.get(f"/api/game/{self.game.pk}/lineup/{path}")

    def test_fresh_detail_resolves_v1_after_correction(self) -> None:
        response = self.get(f"revisions/{self.v1.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("no-cache", response["Cache-Control"])
        body = response.json()
        revision = body["revision"]
        self.assertEqual(revision["version"], 1)
        self.assertEqual(
            (revision["radiant_state_id"], revision["dire_state_id"]),
            tuple(str(pk) for pk in self.v1_states),
        )
        radiant = body["states"][revision["radiant_state_id"]]
        self.assertEqual(radiant["payload"]["name"], "glh team 0")
        self.assertIn(self.fx.members[0].pk, radiant["payload"]["member_ids"])
        self.assertEqual(body["active_revision_id"], str(self.v2.pk))
        self.assertEqual(body["active_version"], 2)
        self.assertTrue(body["people"][str(self.fx.members[0].pk)]["available"])

    def test_history_is_newest_first_with_correction_chain(self) -> None:
        body = self.get("history/").json()
        versions = [r["version"] for r in body["revisions"]]
        self.assertEqual(versions, [2, 1])
        self.assertEqual(body["revisions"][0]["previous_revision_id"], str(self.v1.pk))
        self.assertFalse(body["revisions"][0]["previous_revision_unavailable"])
        self.assertIsNone(body["next_cursor"])
        v2_radiant = body["states"][body["revisions"][0]["radiant_state_id"]]
        self.assertEqual(v2_radiant["payload"]["name"], "Renamed")

    def test_staff_see_actor_and_reason(self) -> None:
        body = self.get("history/", self.a_staff).json()
        self.assertEqual(body["revisions"][0]["reason"], "Roster changed before start")
        self.assertEqual(body["revisions"][0]["actor_id"], self.a_staff.pk)
        self.assertEqual(
            body["people"][str(self.a_staff.pk)]["username"], self.a_staff.username
        )
        public = self.get("history/").json()
        self.assertNotIn("reason", public["revisions"][0])
        self.assertNotIn("actor_id", public["revisions"][0])
        self.assertNotIn(str(self.a_staff.pk), public["people"])

    def test_cursor_pagination_is_bound_to_the_game(self) -> None:
        first = self.get("history/?limit=1").json()
        self.assertEqual([r["version"] for r in first["revisions"]], [2])
        self.assertEqual(first["next_cursor"], encode_cursor(self.game.pk, 2))
        second = self.get(f"history/?limit=1&cursor={first['next_cursor']}").json()
        self.assertEqual([r["version"] for r in second["revisions"]], [1])
        self.assertIsNone(second["next_cursor"])
        foreign = encode_cursor(self.game.pk + 1, 2)
        self.assertEqual(self.get(f"history/?cursor={foreign}").status_code, 400)
        self.assertEqual(self.get("history/?cursor=%%%").status_code, 400)

    def test_limits_are_bounded(self) -> None:
        self.assertEqual(self.get("history/?limit=101").status_code, 400)
        self.assertEqual(self.get("history/?limit=0").status_code, 400)
        self.assertEqual(self.get("history/?limit=100").status_code, 200)

    def test_revision_bound_to_path_game(self) -> None:
        other = self.fx.game(radiant_team=self.fx.teams[1], dire_team=self.fx.teams[2])
        self.client.force_authenticate(None)
        response = self.client.get(
            f"/api/game/{other.pk}/lineup/revisions/{self.v1.pk}/"
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.get(f"revisions/{uuid.uuid4()}/").status_code, 404)

    def test_deleted_game_is_recorded_staff_only(self) -> None:
        Game.objects.filter(pk=self.game.pk).delete()
        self.assertEqual(GameLineupRevision.objects.count(), 2)
        self.assertEqual(self.get("history/").status_code, 404)
        self.assertEqual(self.get(f"revisions/{self.v1.pk}/").status_code, 404)
        self.fx.tournament.delete()
        self.assertEqual(self.get("history/", self.b_staff).status_code, 404)
        staff = self.get("history/", self.a_staff)
        self.assertEqual(staff.status_code, 200)
        body = staff.json()
        self.assertEqual(len(body["revisions"]), 2)
        self.assertIsNone(body["active_revision_id"])
        self.assertEqual(
            self.get(f"revisions/{self.v1.pk}/", self.a_staff).status_code, 200
        )

    def test_deleted_game_forged_cursor_is_404_for_non_staff(self) -> None:
        correct_game_lineup(
            self.game.pk,
            expected_version=2,
            actor_id=self.a_staff.pk,
            reason="Third",
        )
        Game.objects.filter(pk=self.game.pk).delete()
        forged = encode_cursor(self.game.pk, 3)
        for user in (None, self.b_staff):
            response = self.get(f"history/?limit=1&cursor={forged}", user)
            self.assertEqual(response.status_code, 404)
        staff = self.get(f"history/?limit=1&cursor={forged}", self.a_staff).json()
        self.assertEqual([r["version"] for r in staff["revisions"]], [2])
        self.assertEqual(staff["next_cursor"], encode_cursor(self.game.pk, 2))

    def test_denied_page_has_no_continuation_cursor(self) -> None:
        self.fx.tournament.league = self.league_b
        self.fx.tournament.save(update_fields=["league"])
        body = self.get("history/?limit=1").json()
        self.assertEqual(body["revisions"], [])
        self.assertIsNone(body["next_cursor"])
        staff = self.get("history/?limit=1", self.a_staff).json()
        self.assertEqual(staff["next_cursor"], encode_cursor(self.game.pk, 2))

    def test_moved_tournament_hides_old_scope_from_new_owner(self) -> None:
        self.fx.tournament.league = self.league_b
        self.fx.tournament.save(update_fields=["league"])
        for user in (None, self.b_staff):
            body = self.get("history/", user).json()
            self.assertEqual(body["revisions"], [])
            self.assertEqual(body["states"], {})
            self.assertIsNone(body["active_revision_id"])
            self.assertEqual(
                self.get(f"revisions/{self.v1.pk}/", user).status_code, 404
            )
        self.assertEqual(len(self.get("history/", self.a_staff).json()["revisions"]), 2)

    def test_inaccessible_predecessor_is_marked_unavailable(self) -> None:
        self.fx.tournament.league = self.league_b
        self.fx.tournament.save(update_fields=["league"])
        v3 = correct_game_lineup(
            self.game.pk,
            expected_version=2,
            actor_id=self.b_staff.pk,
            reason="Recorded under new owner",
        )
        body = self.get("history/").json()
        self.assertEqual([r["id"] for r in body["revisions"]], [str(v3.pk)])
        self.assertIsNone(body["revisions"][0]["previous_revision_id"])
        self.assertTrue(body["revisions"][0]["previous_revision_unavailable"])
        self.assertEqual(body["active_revision_id"], str(v3.pk))
        self.assertNotIn(str(self.v1.pk), str(body))
        self.assertNotIn(str(self.v2.pk), str(body))

    def test_query_count_is_fixed_by_page(self) -> None:
        for version in range(3, 8):
            correct_game_lineup(
                self.game.pk,
                expected_version=version - 1,
                actor_id=self.a_staff.pk,
                reason=f"again {version}",
            )

        def count(limit: int) -> int:
            self.client.force_authenticate(None)
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(
                    f"/api/game/{self.game.pk}/lineup/history/?limit={limit}"
                )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["revisions"]), limit)
            return len(queries)

        self.assertEqual(count(1), count(7))
        self.assertLessEqual(count(7), 8)

    def test_response_size_is_bounded_by_page(self) -> None:
        for version in range(3, 13):
            correct_game_lineup(
                self.game.pk,
                expected_version=version - 1,
                actor_id=self.a_staff.pk,
                reason=f"again {version}",
            )

        def size(limit: int) -> int:
            self.client.force_authenticate(None)
            response = self.client.get(
                f"/api/game/{self.game.pk}/lineup/history/?limit={limit}"
            )
            self.assertEqual(len(response.json()["revisions"]), limit)
            return len(response.content)

        one, five, twelve = size(1), size(5), size(12)
        per_revision = (twelve - one) / 11
        self.assertLessEqual(five, one + 4 * per_revision * 1.25)
        self.assertLess(per_revision, 2048)
        self.assertLess(twelve, 12 * one)
