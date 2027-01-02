"""Every resolver agrees on who owns a tournament: league's org, own org, event's org."""

from cacheops.conf import settings as cacheops_settings
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.dm.ledger import _tournament_org
from discordbot.server_management.channels_service import scope_org_id
from events.models import Event
from league.models import League
from lobby.services import _staff_organization, lobby_admins
from org.models import Organization, OrgUser
from tournament.models import Game, Team, Tournament
from tournament.permissions import can_edit_tournament, can_manage_game
from tournament.services.ownership import (
    direct_organization,
    direct_organization_id,
    own_organization,
    tournament_organization,
)
from tournament.services.team_audit import log_snapshot_fields
from tournament.services.team_state_payload import owning_organization

type Case = tuple[str | None, str | None, str | None, str | None]

ORGLESS_LEAGUE_WITH_EVENT: Case = ("orgless", None, "B", "B")

# (league, own organization, event organization, expected owner)
CASES: tuple[Case, ...] = (
    (None, "A", None, "A"),
    (None, "A", "B", "A"),
    ("A", "B", None, "A"),
    ("orgless", "A", "B", "A"),
    ("A", None, "B", "A"),
    (None, None, "B", "B"),
    (None, None, None, None),
    ORGLESS_LEAGUE_WITH_EVENT,
)


class OwnershipFixture(TestCase):
    def setUp(self) -> None:
        self.orgs: dict[str, Organization] = {
            key: Organization.objects.create(name=f"Ownership {key}") for key in "AB"
        }
        self.leagues: dict[str, League] = {
            "A": League.objects.create(name="Of A", organization=self.orgs["A"]),
            "B": League.objects.create(name="Of B", organization=self.orgs["B"]),
            "orgless": League.objects.create(name="Orgless"),
        }
        self.staff: dict[str, CustomUser] = {}
        for index, (key, org) in enumerate(self.orgs.items()):
            self.staff[key] = self.make_user(f"staff_{key}", 7100 + index)
            org.staff.add(self.staff[key])
        self.outsider = self.make_user("outsider", 7200)

    def make_user(self, name: str, steam_account_id: int) -> CustomUser:
        return CustomUser.objects.create_user(
            username=f"ownership_{name}",
            password="x",
            steam_account_id=steam_account_id,
        )

    def make_tournament(
        self, league: str | None, own: str | None, event: str | None
    ) -> Tournament:
        tournament = Tournament.objects.create(
            name=f"{league}/{own}/{event}",
            date_played=timezone.now(),
            league=self.leagues[league] if league else None,
            organization=self.orgs[own] if own else None,
        )
        if event:
            Event.objects.create(
                organization=self.orgs[event],
                name=f"Source of {tournament.pk}",
                scheduled_at=timezone.now(),
                tournament=tournament,
            )
        return Tournament.objects.nocache().get(pk=tournament.pk)

    def org_id(self, key: str | None) -> int | None:
        return self.orgs[key].pk if key else None


class OwnershipParityTests(OwnershipFixture):
    def test_every_resolver_names_the_same_owner(self) -> None:
        for case in CASES:
            league, own, event, expected = case
            tournament = self.make_tournament(league, own, event)
            owner = tournament_organization(tournament)
            resolved = {
                "tournament_organization": owner.pk if owner else None,
                "owning_organization": Tournament.objects.nocache()
                .annotate(owner_id=owning_organization())
                .values_list("owner_id", flat=True)
                .get(pk=tournament.pk),
                "scope_org_id": scope_org_id(tournament),
                "dm_ledger": _tournament_org(tournament.pk),
            }
            for resolver, org_id in resolved.items():
                with self.subTest(case=case, resolver=resolver):
                    self.assertEqual(org_id, self.org_id(expected))

    def test_staff_organization_matches_except_for_an_orgless_league(self) -> None:
        for case in CASES:
            league, own, event, owner = case
            expected = None if case == ORGLESS_LEAGUE_WITH_EVENT else owner
            with self.subTest(case=case):
                found = _staff_organization(self.make_tournament(league, own, event))
                self.assertEqual(found.pk if found else None, self.org_id(expected))

    def test_only_the_owners_staff_can_edit(self) -> None:
        for case in CASES:
            league, own, event, owner = case
            editors = None if case == ORGLESS_LEAGUE_WITH_EVENT else owner
            tournament = self.make_tournament(league, own, event)
            for key, user in self.staff.items():
                with self.subTest(case=case, staff_of=key):
                    self.assertIs(can_edit_tournament(user, tournament), key == editors)
            with self.subTest(case=case, staff_of=None):
                self.assertIs(can_edit_tournament(self.outsider, tournament), False)

    def test_team_log_records_the_owner(self) -> None:
        null_rows: tuple[Case, ...] = (("A", None, "B", "B"), (None, None, "B", "B"))
        for case in (*(c for c in CASES if c[1]), *null_rows):
            league, own, event, expected = case
            with self.subTest(case=case):
                team = Team.objects.create(
                    tournament=self.make_tournament(league, own, event), name="Logged"
                )
                self.assertEqual(
                    log_snapshot_fields(team)["organization_id"], self.org_id(expected)
                )

    def test_direct_organization_ignores_the_event(self) -> None:
        for case in CASES:
            league, own, event, owner = case
            expected = self.org_id(owner if own or league == "A" else None)
            with self.subTest(case=case):
                tournament = self.make_tournament(league, own, event)
                direct = direct_organization(tournament)
                self.assertEqual(direct.pk if direct else None, expected)
                self.assertEqual(direct_organization_id(tournament), expected)

    def test_no_tournament_has_no_organization(self) -> None:
        self.assertIsNone(own_organization(None))
        self.assertIsNone(direct_organization(None))
        self.assertIsNone(direct_organization_id(None))

    def test_departed_staff_of_the_owner_cannot_edit(self) -> None:
        tournament = self.make_tournament(None, "A", None)
        staff = self.staff["A"]
        self.assertIs(can_edit_tournament(staff, tournament), True)
        self.assertEqual(lobby_admins(tournament), [staff.steam_account_id])
        OrgUser.objects.update_or_create(
            user=staff, organization=self.orgs["A"], defaults={"is_active": False}
        )
        self.assertIs(can_edit_tournament(staff, tournament), False)
        self.assertEqual(lobby_admins(tournament), [])


class GamePermissionTests(OwnershipFixture):
    def make_game(self, league: str | None, own: str | None, event: str | None) -> Game:
        return Game.objects.create(tournament=self.make_tournament(league, own, event))

    def test_own_orgs_staff_manage_games_their_league_does_not_cover(self) -> None:
        for league in (None, "orgless"):
            with self.subTest(league=league):
                game = self.make_game(league, "A", "B")
                self.assertIs(can_manage_game(self.staff["A"], game), True)
                self.assertIs(can_manage_game(self.staff["B"], game), False)
                self.assertIs(can_manage_game(self.outsider, game), False)

    def test_own_orgs_staff_manage_a_game_with_an_orgless_league(self) -> None:
        game = self.make_game(None, "A", None)
        game.league = self.leagues["orgless"]
        game.save()
        self.assertIs(can_manage_game(self.staff["A"], game), True)

    def test_another_orgs_league_keeps_own_orgs_staff_out(self) -> None:
        game = self.make_game("B", "A", None)
        self.assertIs(can_manage_game(self.staff["A"], game), False)
        self.assertIs(can_manage_game(self.staff["B"], game), True)

    def test_event_orgs_staff_stay_denied(self) -> None:
        game = self.make_game(None, None, "B")
        self.assertIs(can_manage_game(self.staff["B"], game), False)


class DeletedOrganizationTests(OwnershipFixture):
    def test_a_deleted_organization_reads_as_none(self) -> None:
        tournament = self.make_tournament(None, "A", None)
        pk = Game.objects.create(tournament=tournament).pk
        game = Game.objects.nocache().select_related("tournament").get(pk=pk)
        Organization.objects.get(pk=self.orgs["A"].pk).delete()

        self.assertIsNotNone(game.tournament.organization_id)
        self.assertIsNone(own_organization(game.tournament))
        self.assertIsNone(direct_organization_id(game.tournament))
        self.assertIs(can_edit_tournament(self.staff["A"], game.tournament), False)
        self.assertIs(can_manage_game(self.staff["A"], game), False)


class DeletedOrganizationCacheTests(TransactionTestCase):
    def test_advance_winner_refuses_after_the_organization_is_deleted(self) -> None:
        if not cacheops_settings.CACHEOPS_ENABLED:
            self.skipTest("cacheops disabled")
        org = Organization.objects.create(name="Doomed Org")
        tournament = Tournament.objects.create(
            name="Doomed Cup", date_played=timezone.now(), organization=org
        )
        game = Game.objects.create(tournament=tournament)
        client = APIClient()
        client.force_authenticate(
            CustomUser.objects.create_user(username="doomed_outsider", password="x")
        )
        url = f"/api/bracket/games/{game.pk}/advance-winner/"
        self.assertEqual(client.post(url, {"winner": "radiant"}).status_code, 403)
        Organization.objects.get(pk=org.pk).delete()
        self.assertEqual(client.post(url, {"winner": "radiant"}).status_code, 403)
