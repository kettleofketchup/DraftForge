"""Event assignments confer admin access to the linked tournament only."""

from datetime import timedelta
from unittest.mock import patch

from rest_framework.test import APIClient

from events.permissions import has_event_staff_access
from events.staff import set_staff
from events.tests.base import EventTestCase
from events.tournament_sync import create_tournament_for_event
from league.models import League
from lobby.services import lobby_admins
from org.models import Organization, OrgUser
from tournament.models import Game, Team, Tournament
from tournament.permissions import can_edit_tournament, can_manage_game


class EventTournamentAdminTests(EventTestCase):
    def setUp(self) -> None:
        self.tournament = create_tournament_for_event(self.event)
        self.other = Tournament.objects.create(
            name="Same league", date_played=self.event.scheduled_at, league=self.league
        )
        self.host, self.helper = self.user_incomplete, self.user
        set_staff(
            self.event,
            actor=self.admin,
            host_id=self.host.pk,
            helper_ids=[self.helper.pk],
        )
        self.client = APIClient()
        self.client.force_authenticate(self.helper)
        self.url = f"/api/tournaments/{self.tournament.pk}/"

    def test_direct_assignments_grant_only_this_tournament(self) -> None:
        for actor in (self.host, self.helper):
            self.client.force_authenticate(actor)
            self.assertFalse(has_event_staff_access(actor, self.event))
            self.assertTrue(
                self.client.get(self.url + "viewer/").json()["can_edit_tournament"]
            )
            response = self.client.patch(
                self.url, {"name": actor.username}, format="json"
            )
            self.assertEqual(response.status_code, 200, response.content)
            self.tournament.refresh_from_db()
            self.assertEqual(self.tournament.name, actor.username)
            denied = self.client.patch(
                f"/api/tournaments/{self.other.pk}/",
                {"name": "Wrong cup"},
                format="json",
            )
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(self.client.delete(self.url).status_code, 403)
            self.assertEqual(
                self.client.post(self.url + "import-csv/").status_code, 403
            )
            self.assertEqual(
                self.client.patch(
                    self.url, {"league_id_write": None}, format="json"
                ).status_code,
                400,
            )

    def test_helper_can_create_teams_games_and_advance_the_bracket(self) -> None:
        teams = []
        for name in ("Radiant", "Dire"):
            response = self.client.post(
                "/api/teams/",
                {"tournament_id": self.tournament.pk, "name": name},
                format="json",
            )
            self.assertEqual(response.status_code, 201, response.content)
            teams.append(response.json()["pk"])
        response = self.client.post(
            "/api/games/",
            {
                "tournament_id": self.tournament.pk,
                "radiant_team_id": teams[0],
                "dire_team_id": teams[1],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        game = Game.objects.get(pk=response.json()["pk"])
        game.league = self.league
        game.save(update_fields=["league"])
        self.assertTrue(can_manage_game(self.helper, game))
        result = self.client.post(
            f"/api/bracket/games/{game.pk}/advance-winner/",
            {"winner": "radiant"},
            format="json",
        )
        self.assertEqual(result.status_code, 200, result.content)
        game.refresh_from_db()
        self.assertEqual(game.winning_team_id, teams[0])
        with patch(
            "steam.functions.api.auto_assign_matches_by_time", return_value={}
        ) as assign:
            response = self.client.post(
                "/api/steam/auto-assign/", {"tournament_id": self.tournament.pk}
            )
            self.assertEqual(response.status_code, 200, response.content)
            assign.assert_called_once()

    def test_cannot_write_games_or_move_teams_to_another_tournament(self) -> None:
        for path in ("/api/games/", "/api/game/register"):
            body = {"tournament_id": self.other.pk, "tournament": self.tournament.pk}
            self.assertEqual(
                self.client.post(path, body, format="json").status_code, 403
            )
        game = Game.objects.create(tournament=self.tournament)
        team = Team.objects.create(tournament=self.tournament, name="Own")
        for path in (f"/api/games/{game.pk}/", f"/api/teams/{team.pk}/"):
            response = self.client.patch(
                path, {"tournament_id": self.other.pk}, format="json"
            )
            self.assertEqual(response.status_code, 403, response.content)
        foreign = Team.objects.create(tournament=self.other, name="Other")
        for path, field in (
            (f"/api/games/{game.pk}/", "radiant_team_id"),
            (self.url, "winning_team"),
        ):
            response = self.client.patch(path, {field: foreign.pk}, format="json")
            self.assertEqual(response.status_code, 400, response.content)
        game.league = League.objects.create(name="Other league", organization=self.org)
        self.assertFalse(can_manage_game(self.helper, game))

    def test_cards_and_new_lobbies_follow_current_assignments(self) -> None:
        def cards() -> dict[int, int | None]:
            response = self.client.get("/api/tournaments-list/?bucket=upcoming&page=1")
            self.assertEqual(response.status_code, 200, response.content)
            return {
                r["pk"]: r.get("event_admin_user_id")
                for r in response.json()["results"]
            }

        self.assertEqual(
            cards(), {self.tournament.pk: self.helper.pk, self.other.pk: None}
        )
        self.assertIn(self.helper.steam_account_id, lobby_admins(self.tournament))
        self.assertNotIn(self.helper.steam_account_id, lobby_admins(self.other))
        self.client.force_authenticate(self.unrelated_user)
        self.assertIsNone(cards()[self.tournament.pk])
        self.client.force_authenticate(self.helper)
        with patch("tournament.broadcast.send") as send:
            with self.captureOnCommitCallbacks(execute=True):
                set_staff(
                    self.event, actor=self.admin, host_id=self.host.pk, helper_ids=[]
                )
        send.assert_called_once_with(
            self.tournament.pk,
            {"type": "tournament.update", "kind": "settings", "team_id": None},
        )
        self.assertIsNone(cards()[self.tournament.pk])
        self.assertFalse(
            self.client.get(self.url + "viewer/").json()["can_edit_tournament"]
        )
        self.assertNotIn(self.helper.steam_account_id, lobby_admins(self.tournament))
        self.assertEqual(
            self.client.patch(self.url, {"name": "Revoked"}).status_code, 403
        )

    def test_active_account_and_membership_in_the_owning_org_are_required(self) -> None:
        self.helper.is_active = False
        self.helper.save(update_fields=["is_active"])
        self.assertFalse(can_edit_tournament(self.helper, self.tournament))
        self.helper.is_active = True
        self.helper.save(update_fields=["is_active"])
        other = Organization.objects.create(name="Other organization")
        OrgUser.objects.create(organization=other, user=self.helper)
        OrgUser.objects.filter(user=self.helper, organization=self.org).delete()
        self.assertFalse(can_edit_tournament(self.helper, self.tournament))
        self.tournament.league = League.objects.create(
            name="Foreign league", organization=other
        )
        self.tournament.save(update_fields=["league"])
        self.assertFalse(can_edit_tournament(self.host, self.tournament))

    def test_only_the_owning_event_grants_access_and_league_roles_survive(self) -> None:
        self.make_event(
            scheduled_at=self.event.scheduled_at + timedelta(days=1),
            tournament=self.tournament,
        )
        self.assertFalse(can_edit_tournament(self.helper, self.tournament))
        self.assertTrue(can_edit_tournament(self.league_staff, self.tournament))
