from datetime import datetime, time
from datetime import timezone as dt_timezone
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import HeroDraftState
from draft.serializers.hero import HeroDraftSerializer
from draft.services.hero import new_herodraft_for_game
from draft.services.hero_state import herodraft_state_queryset
from lobby import services as lobby_services
from lobby.events import release_game
from lobby.models import GameLobby
from lobby.tests.helpers import lobby_settings, make_game, make_team, make_user
from steam.functions.game_linking import (
    _link_game_to_match,
    auto_link_matches_for_tournament,
    check_match_for_games,
)
from steam.models import GameMatchSuggestion, Match, PlayerMatchStats
from tournament.models import Game, GameLineupRevision, Team, Tournament
from tournament.models.game_lineup import LineupKind, LineupStatus
from tournament.models.team_log import TeamLogVia
from tournament.services.game_lifecycle import LineupError
from tournament.services.game_lineup import correct_game_lineup, lock_game_lineup
from tournament.services.team_management import rename
from tournament.tests.game_lineup_fixtures import LineupFixture

FORBIDDEN_KEYS = {"reason", "actor_id", "password"}


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        found = set(value)
        for item in value.values():
            found |= _keys(item)
        return found
    if isinstance(value, list):
        return set().union(*(_keys(item) for item in value)) if value else set()
    return set()


def _fresh(game: Game) -> Game:
    return Game.objects.nocache().get(pk=game.pk)


@lobby_settings
@override_settings(CACHEOPS_ENABLED=False)
@mock.patch("lobby.tasks.close_dota_lobby.delay")
@mock.patch("lobby.tasks.create_dota_lobby.delay")
class LobbyLineupTests(TestCase):
    def setUp(self) -> None:
        self.game = make_game()
        self.staff = CustomUser.objects.create_superuser(
            username="lli-staff", password="x", email="lli@example.com"
        )

    def test_lobby_create_locks_before_building_the_request(self, *_: object) -> None:
        claim = lobby_services.claim_lobby(self.game.pk)
        self.assertTrue(claim.created, claim.eligibility)
        game = _fresh(self.game)
        self.assertEqual(game.active_lineup.kind, LineupKind.LOBBY_LOCK)
        revision = game.active_lineup
        pinned = set(revision.radiant_state.payload["member_ids"])
        sent = {
            p["account_id"]
            for p in claim.game_lobby.request["teams"]["radiant"]["players"]
        }
        expected = set(
            CustomUser.objects.filter(pk__in=pinned).values_list(
                "steam_account_id", flat=True
            )
        )
        self.assertEqual(sent, expected)

    def test_lobby_reuses_an_explicit_lock_and_its_roster(self, *_: object) -> None:
        revision = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.staff.pk
        )
        team = self.game.radiant_team
        leaver = next(u for u in team.members.all() if u.pk != team.captain_id)
        team.members.remove(leaver)
        team.members.add(make_user())
        rename(team, "Renamed later", actor=self.staff, via=TeamLogVia.WEB)
        claim = lobby_services.claim_lobby(
            self.game.pk, trigger=GameLobby.Trigger.MANUAL
        )
        self.assertTrue(claim.created, claim.eligibility)
        self.assertEqual(_fresh(self.game).active_lineup_id, revision.pk)
        self.assertEqual(GameLineupRevision.objects.count(), 1)
        radiant = claim.game_lobby.request["teams"]["radiant"]
        self.assertEqual(radiant["name"], "Ravens")
        self.assertIn(
            leaver.steam_account_id, {p["account_id"] for p in radiant["players"]}
        )
        self.assertIn("Ravens vs Owls", claim.game_lobby.request["name"])

    def test_match_start_reuses_lock_and_abandon_keeps_it(self, *_: object) -> None:
        claim = lobby_services.claim_lobby(self.game.pk)
        lock_id = _fresh(self.game).active_lineup_id
        game = _fresh(self.game)
        game.status = "live"
        game.save(update_fields=["status"])
        game = _fresh(self.game)
        self.assertEqual((game.active_lineup_id, game.lineup_version), (lock_id, 1))
        row = claim.game_lobby
        row.match_started_at = timezone.now()
        row.provisional_scored = False
        row.save()
        fields = release_game(row, game)
        self.assertEqual(fields, ["status"])
        game.save(update_fields=fields)
        game = _fresh(self.game)
        self.assertEqual(game.status, "pending")
        self.assertEqual((game.active_lineup_id, game.lineup_version), (lock_id, 1))

    def test_bracket_team_change_releases_a_pending_lobby_lock(
        self, *_: object
    ) -> None:
        claim = lobby_services.claim_lobby(self.game.pk)
        first = _fresh(self.game).active_lineup
        replacement = make_game(self.game.tournament).radiant_team
        game = _fresh(self.game)
        game.radiant_team = replacement
        game.save(update_fields=["radiant_team"])
        game = _fresh(self.game)
        self.assertIsNone(game.active_lineup_id)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LIVE_PREVIEW)
        self.assertEqual(game.lineup_version, 1)
        claim.game_lobby.refresh_from_db()
        self.assertTrue(claim.game_lobby.ended)
        again = lobby_services.claim_lobby(self.game.pk)
        self.assertTrue(again.created, again.eligibility)
        second = _fresh(self.game).active_lineup
        self.assertEqual((second.version, second.previous_id), (2, first.pk))
        self.assertEqual(second.radiant_team_identity_id, replacement.pk)
        self.assertTrue(GameLineupRevision.objects.filter(pk=first.pk).exists())

    def test_explicit_lock_still_requires_a_correction(self, *_: object) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.staff.pk)
        replacement = make_game(self.game.tournament).radiant_team
        game = _fresh(self.game)
        game.radiant_team = replacement
        with self.assertRaises(LineupError) as caught:
            game.save(update_fields=["radiant_team"])
        self.assertEqual(caught.exception.code, "lineup_correction_required")

    def test_unknown_lineup_game_keeps_live_roster_for_lobby(self, *_: object) -> None:
        game = make_game(
            self.game.tournament,
            historical_lineup_status=LineupStatus.UNKNOWN_PRE_ROLLOUT,
        )
        claim = lobby_services.claim_lobby(game.pk)
        self.assertTrue(claim.created, claim.eligibility)
        fresh = _fresh(game)
        self.assertEqual(
            fresh.historical_lineup_status, LineupStatus.UNKNOWN_PRE_ROLLOUT
        )
        self.assertIsNone(fresh.active_lineup_id)
        self.assertFalse(GameLineupRevision.objects.filter(game_identity_id=game.pk))

    def test_correction_refused_while_active_lobby_holds_roster(
        self, *_: object
    ) -> None:
        claim = lobby_services.claim_lobby(self.game.pk)
        self.game.radiant_team.members.add(make_user())
        with self.assertRaises(LineupError) as caught:
            correct_game_lineup(
                self.game.pk,
                expected_version=1,
                actor_id=self.staff.pk,
                reason="Recapture roster",
            )
        self.assertEqual(caught.exception.code, "lineup_active_lobby")
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(GameLineupRevision.objects.count(), 1)
        lobby_services.close_lobby(claim.game_lobby, "staff_closed")
        revision = correct_game_lineup(
            self.game.pk,
            expected_version=1,
            actor_id=self.staff.pk,
            reason="Recapture roster",
        )
        self.assertEqual(revision.version, 2)

    def test_bracket_save_refused_while_in_game_lobby_holds_lineup(
        self, *_: object
    ) -> None:
        claim = lobby_services.claim_lobby(self.game.pk)
        game = _fresh(self.game)
        game.status = "live"
        game.save(update_fields=["status"])
        GameLobby.objects.filter(pk=claim.game_lobby.pk).update(state="in_game")
        replacement = make_team(self.game.tournament, "Herons")
        client = APIClient()
        client.force_authenticate(self.staff)
        response = client.post(
            f"/api/bracket/tournaments/{self.game.tournament_id}/save/",
            {
                "matches": [
                    {
                        "id": "m",
                        "round": game.round,
                        "position": game.position,
                        "bracketType": game.bracket_type,
                        "radiantTeam": {"pk": replacement.pk},
                        "direTeam": {"pk": game.dire_team_id},
                        "status": "live",
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "lineup_active_lobby")
        self.assertEqual(GameLineupRevision.objects.count(), 1)
        self.assertEqual(_fresh(self.game).radiant_team_id, game.radiant_team_id)

    def test_correction_ignores_leftover_lobby_while_lobbies_disabled(
        self, *_: object
    ) -> None:
        lobby_services.claim_lobby(self.game.pk)
        self.game.radiant_team.members.add(make_user())
        with self.settings(DOTA_LOBBY_ENABLED=False):
            revision = correct_game_lineup(
                self.game.pk,
                expected_version=1,
                actor_id=self.staff.pk,
                reason="Recapture roster",
            )
        self.assertEqual(revision.version, 2)

    def test_lobby_and_bracket_broadcasts_omit_private_fields(self, *_: object) -> None:
        replacement = make_game(self.game.tournament).radiant_team
        with (
            mock.patch("lobby.broadcast.send") as lobby_send,
            mock.patch("tournament.broadcast.send") as bracket_send,
        ):
            with self.captureOnCommitCallbacks(execute=True):
                lobby_services.queue_create(self.game)
            lobby = GameLobby.objects.get(game=self.game, ended=False)
            password = lobby.password
            with self.captureOnCommitCallbacks(execute=True):
                correct_game_lineup(
                    self.game.pk,
                    expected_version=1,
                    actor_id=self.staff.pk,
                    reason="Private correction note",
                    radiant_team_id=replacement.pk,
                )
        lobby_messages = [m for call in lobby_send.call_args_list for m in call.args[1]]
        bracket_messages = [call.args[1] for call in bracket_send.call_args_list]
        self.assertTrue(lobby_messages)
        self.assertTrue(bracket_messages)
        messages = [*lobby_messages, *bracket_messages]
        self.assertFalse(_keys(messages) & FORBIDDEN_KEYS)
        self.assertNotIn("Private correction note", str(messages))
        if password:
            self.assertNotIn(password, str(messages))

    def test_pregame_lobby_team_change_uses_existing_recreate_flow(
        self, *_: object
    ) -> None:
        lobby_services.claim_lobby(self.game.pk)
        replacement = make_game(self.game.tournament).radiant_team
        revision = correct_game_lineup(
            self.game.pk,
            expected_version=1,
            actor_id=self.staff.pk,
            reason="Wrong team",
            radiant_team_id=replacement.pk,
        )
        self.assertEqual(revision.radiant_team_identity_id, replacement.pk)
        self.assertFalse(GameLobby.objects.filter(game=self.game, ended=False).exists())


@override_settings(CACHEOPS_ENABLED=False)
class HeroDraftLineupTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("hdl")
        self.game = self.fx.game()
        self.draft = new_herodraft_for_game(self.game)

    def serialize(self) -> dict[str, object]:
        return HeroDraftSerializer(
            herodraft_state_queryset().get(pk=self.draft.pk)
        ).data

    def _team(self, data: dict[str, object], team_id: int) -> dict[str, object]:
        return next(t for t in data["draft_teams"] if t["tournament_team"] == team_id)

    def test_unpinned_hero_draft_stays_live(self) -> None:
        rename(self.fx.teams[0], "Live name", actor=self.fx.staff, via=TeamLogVia.WEB)
        side = self._team(self.serialize(), self.fx.teams[0].pk)
        self.assertEqual(side["team_name"], "Live name")
        self.assertIsNone(side["team_state_id"])
        self.assertIsNone(side["pinned_members"])

    def test_pinned_hero_draft_shows_recorded_roster(self) -> None:
        revision = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
        )
        team = self.fx.teams[0]
        rename(team, "Renamed later", actor=self.fx.staff, via=TeamLogVia.WEB)
        team.members.remove(self.fx.members[0])
        data = self.serialize()
        side = self._team(data, team.pk)
        self.assertEqual(side["team_name"], "hdl team 0")
        self.assertEqual(side["team_state_id"], str(revision.radiant_state_id))
        self.assertIn(self.fx.members[0].pk, [m["pk"] for m in side["pinned_members"]])
        self.assertNotIn(self.fx.members[0].pk, [m["pk"] for m in side["members"]])
        self.assertEqual(side["captain"]["pk"], team.captain_id)
        self.assertEqual(data["lineup"]["active_revision_id"], str(revision.pk))
        self.assertFalse(_keys(data) & FORBIDDEN_KEYS)

    def test_pinned_lineup_keeps_live_members_for_turn_checks(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        team = self.fx.teams[0]
        removed = self.fx.members[0]
        substitute = CustomUser.objects.create_user(username="hdl-substitute")
        team.members.remove(removed)
        team.members.add(substitute)
        side = self._team(self.serialize(), team.pk)
        live = [m["pk"] for m in side["members"]]
        pinned = [m["pk"] for m in side["pinned_members"]]
        self.assertIn(substitute.pk, live)
        self.assertNotIn(removed.pk, live)
        self.assertIn(removed.pk, pinned)
        self.assertNotIn(substitute.pk, pinned)

    def test_pinned_members_follow_the_live_captain_rule(self) -> None:
        captain = CustomUser.objects.create_user(username="hdl-outside-cap")
        team = Team.objects.create(
            name="hdl outside", tournament=self.fx.tournament, captain=captain
        )
        team.members.add(self.fx.members[2])
        game = self.fx.game(radiant_team=team, position=2)
        draft = new_herodraft_for_game(game)
        lock_game_lineup(game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        data = HeroDraftSerializer(herodraft_state_queryset().get(pk=draft.pk)).data
        side = self._team(data, team.pk)
        self.assertEqual(
            [m["pk"] for m in side["pinned_members"]], [self.fx.members[2].pk]
        )
        self.assertEqual(side["pinned_member_ids"], [self.fx.members[2].pk])
        self.assertEqual(side["pinned_captain_id"], captain.pk)

    def test_captain_change_resets_pregame_draft(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        self.draft.state = HeroDraftState.ROLLING
        self.draft.save()
        team = self.fx.teams[0]
        team.captain = self.fx.members[0]
        team.save()
        with self.captureOnCommitCallbacks(execute=False):
            correct_game_lineup(
                self.game.pk,
                expected_version=1,
                actor_id=self.fx.staff.pk,
                reason="Captain swapped",
            )
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.state, HeroDraftState.WAITING_FOR_CAPTAINS)

    def test_correction_refused_while_hero_draft_underway(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        self.draft.state = HeroDraftState.DRAFTING
        self.draft.save()
        team = self.fx.teams[0]
        team.captain = self.fx.members[0]
        team.save()
        with self.assertRaises(LineupError) as caught:
            correct_game_lineup(
                self.game.pk,
                expected_version=1,
                actor_id=self.fx.staff.pk,
                reason="Captain swapped",
            )
        self.assertEqual(caught.exception.code, "lineup_herodraft_in_progress")
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.state, HeroDraftState.DRAFTING)
        self.assertEqual(_fresh(self.game).lineup_version, 1)

    def test_same_captain_recapture_keeps_draft(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        self.draft.state = HeroDraftState.DRAFTING
        self.draft.save()
        self.fx.teams[0].members.remove(self.fx.members[0])
        correct_game_lineup(
            self.game.pk,
            expected_version=1,
            actor_id=self.fx.staff.pk,
            reason="Member left",
        )
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.state, HeroDraftState.DRAFTING)


@override_settings(CACHEOPS_ENABLED=False)
class SteamLineupTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("sli")
        steam = 76561198100000000
        for index, team in enumerate(self.fx.teams):
            for user in team.members.all():
                CustomUser.objects.filter(pk=user.pk).update(
                    steamid=steam + user.pk * 10 + index
                )
        self.game = self.fx.game()

    def _match(self, radiant_win: bool, *, swap: bool = False) -> Match:
        match = Match.objects.create(
            match_id=9_000_000 + self.game.pk,
            radiant_win=radiant_win,
            duration=1800,
            start_time=1700000000,
            game_mode=2,
            lobby_type=1,
        )
        sides = [self.fx.teams[0], self.fx.teams[1]]
        if swap:
            sides.reverse()
        for slot_base, team in zip((0, 128), sides):
            steam_ids = CustomUser.objects.filter(
                pk__in=[u.pk for u in team.members.all()]
            ).values_list("steamid", flat=True)
            for offset, steam_id in enumerate(steam_ids):
                PlayerMatchStats.objects.create(
                    match=match,
                    steam_id=steam_id,
                    hero_id=offset + 1,
                    kills=0,
                    deaths=0,
                    assists=0,
                    gold_per_min=0,
                    xp_per_min=0,
                    last_hits=0,
                    denies=0,
                    hero_damage=0,
                    tower_damage=0,
                    hero_healing=0,
                    player_slot=slot_base + offset,
                )
        return match

    def test_unpinned_link_pins_before_result(self) -> None:
        _link_game_to_match(_fresh(self.game), self._match(True))
        game = _fresh(self.game)
        self.assertEqual(game.status, "completed")
        self.assertEqual(game.winning_team_id, self.fx.teams[0].pk)
        self.assertEqual(game.active_lineup.kind, LineupKind.AUTOMATIC_START)
        self.assertEqual(game.lineup_version, 1)

    def test_winner_maps_against_pinned_roster_and_actual_sides(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        match = self._match(True, swap=True)
        self.fx.teams[1].members.remove(self.fx.members[1])
        _link_game_to_match(_fresh(self.game), match)
        game = _fresh(self.game)
        self.assertEqual(game.winning_team_id, self.fx.teams[1].pk)
        self.assertEqual(game.lineup_version, 1)

    def test_missing_pinned_steam_mapping_is_insufficient(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        pinned = [u.pk for u in self.fx.teams[1].members.all()]
        newcomer = CustomUser.objects.create_user(
            username="sli-newcomer", steamid=76561198199999999
        )
        self.fx.teams[1].members.add(newcomer)
        match = self._match(True)
        CustomUser.objects.filter(pk__in=pinned).update(steamid=None)
        _link_game_to_match(_fresh(self.game), match)
        game = _fresh(self.game)
        self.assertIsNone(game.winning_team_id)
        self.assertEqual(game.status, "pending")
        self.assertEqual(game.gameid, match.match_id)

    def test_unlink_preserves_the_pin(self) -> None:
        _link_game_to_match(_fresh(self.game), self._match(True))
        lock_id = _fresh(self.game).active_lineup_id
        game = _fresh(self.game)
        game.gameid = None
        game.winning_team = None
        game.status = "pending"
        game.save(update_fields=["gameid", "winning_team", "status"])
        game = _fresh(self.game)
        self.assertEqual((game.active_lineup_id, game.lineup_version), (lock_id, 1))
        self.assertEqual(game.historical_lineup_status, LineupStatus.LOCKED)


@override_settings(CACHEOPS_ENABLED=False)
class SteamAutoLinkLineupErrorTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("sle")
        self.games = [self.fx.game(), self.fx.game(position=2)]
        self.steam_ids = {76561198300000000 + n for n in range(10)}
        self.match = Match.objects.create(
            match_id=9_100_000,
            radiant_win=True,
            duration=1800,
            start_time=int(timezone.now().timestamp()),
            game_mode=2,
            lobby_type=1,
        )
        for slot, steam_id in enumerate(sorted(self.steam_ids)):
            PlayerMatchStats.objects.create(
                match=self.match,
                steam_id=steam_id,
                hero_id=slot + 1,
                kills=0,
                deaths=0,
                assists=0,
                gold_per_min=0,
                xp_per_min=0,
                last_hits=0,
                denies=0,
                hero_damage=0,
                tower_damage=0,
                hero_healing=0,
                player_slot=slot if slot < 5 else 128 + slot - 5,
            )
        played = datetime.fromtimestamp(self.match.start_time, tz=dt_timezone.utc)
        Tournament.objects.filter(pk=self.fx.tournament.pk).update(
            date_played=datetime.combine(
                played.date(), time.min, tzinfo=dt_timezone.utc
            )
        )
        self.stale = LineupError(
            "stale_lineup_version", "Stale lineup version", status_code=409
        )

    def _patches(self, link: mock.Mock) -> tuple[object, object]:
        return (
            mock.patch(
                "steam.functions.game_linking._get_game_player_steam_ids",
                return_value=self.steam_ids,
            ),
            mock.patch("steam.functions.game_linking._link_game_to_match", link),
        )

    def test_tournament_scan_skips_a_lineup_error_and_continues(self) -> None:
        link = mock.Mock(side_effect=[self.stale, None])
        ids, linker = self._patches(link)
        with ids, linker:
            result = auto_link_matches_for_tournament(self.fx.tournament.pk)
        self.assertEqual(link.call_count, 2)
        self.assertEqual(result["auto_linked_count"], 1)

    def test_match_sync_skips_a_lineup_error_and_continues(self) -> None:
        link = mock.Mock(side_effect=[self.stale, None])
        ids, linker = self._patches(link)
        with ids, linker:
            check_match_for_games(self.match)
        self.assertEqual(link.call_count, 2)
        self.assertEqual(
            GameMatchSuggestion.objects.filter(auto_linked=True).count(), 1
        )
