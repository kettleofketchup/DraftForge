"""The HeroDraft WebSocket loader agrees with GET /api/herodraft/<id>/ with cacheops on."""

from typing import Any
from unittest.mock import patch

from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import HeroDraft, HeroDraftState
from draft.serializers.hero import HeroDraftSerializer
from draft.services.hero import new_herodraft_for_game
from draft.services.hero_state import herodraft_state_queryset
from tournament.models import Team
from tournament.models.team_log import TeamLogVia
from tournament.services import team_management
from tournament.services.game_lineup import lock_game_lineup
from tournament.services.team_management import set_captain
from tournament.tests.game_lineup_fixtures import LineupFixture
from user.tests.test_cacheops_integration import _redis_reachable


@override_settings(CACHEOPS_ENABLED=True)
class HeroDraftStateCacheTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._redis_ok = _redis_reachable()

    def setUp(self) -> None:
        if not self._redis_ok:
            self.fail("Cacheops Redis not reachable: cache tests cannot run")
        self.fx = LineupFixture("hdsc")
        self.game = self.fx.game()
        self.draft = new_herodraft_for_game(self.game)
        self.team = self.fx.teams[0]
        self.new_captain = self.fx.members[0]
        self.client = APIClient()

    def ws_state(self) -> dict[str, Any]:
        return HeroDraftSerializer(
            herodraft_state_queryset().get(id=self.draft.pk)
        ).data

    def http_state(self) -> dict[str, Any]:
        response = self.client.get(f"/api/herodraft/{self.draft.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def side(self, data: dict[str, Any]) -> dict[str, Any]:
        return next(
            t for t in data["draft_teams"] if t["tournament_team"] == self.team.pk
        )

    def assert_captain(self, expected: CustomUser) -> None:
        self.assertEqual(self.side(self.http_state())["captain"]["pk"], expected.pk)
        self.assertEqual(self.side(self.ws_state())["captain"]["pk"], expected.pk)

    def set_state(self, state: HeroDraftState) -> None:
        HeroDraft.objects.filter(pk=self.draft.pk).update(state=state)
        self.draft.refresh_from_db()

    def save_captain(self) -> None:
        team = Team.objects.nocache().get(pk=self.team.pk)
        team.captain = self.new_captain
        team.save()

    def test_direct_captain_save_on_waiting_draft(self) -> None:
        old = self.team.captain
        self.assert_captain(old)
        self.save_captain()
        self.assert_captain(self.new_captain)

    def test_direct_captain_save_on_completed_draft(self) -> None:
        self.set_state(HeroDraftState.COMPLETED)
        self.assert_captain(self.team.captain)
        self.save_captain()
        self.assert_captain(self.new_captain)

    def test_set_captain_on_completed_draft(self) -> None:
        self.set_state(HeroDraftState.COMPLETED)
        self.assert_captain(self.team.captain)
        with patch.object(team_management, "broadcast_herodraft_state"):
            set_captain(
                self.team,
                self.new_captain,
                actor=self.fx.staff,
                via=TeamLogVia.WEB,
                reason="r",
            )
        self.assert_captain(self.new_captain)

    def test_lineup_pinned_after_first_read_shows_recorded_members(self) -> None:
        self.assertIsNone(self.side(self.ws_state())["pinned_members"])
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        self.team.members.remove(self.new_captain)
        for data in (self.http_state(), self.ws_state()):
            side = self.side(data)
            self.assertIn(
                self.new_captain.pk, [m["pk"] for m in side["pinned_members"]]
            )
            self.assertNotIn(self.new_captain.pk, [m["pk"] for m in side["members"]])

    def test_loader_query_count_is_fixed_per_draft(self) -> None:
        with self.assertNumQueries(7):
            self.ws_state()
        for index, team in enumerate(self.fx.teams[:2]):
            team.members.add(
                *(
                    CustomUser.objects.create_user(username=f"hdsc-extra{index}-{n}")
                    for n in range(3)
                )
            )
        with self.assertNumQueries(7):
            self.ws_state()
