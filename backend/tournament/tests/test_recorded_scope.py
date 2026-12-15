from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from events.models import Event
from events.tournament_sync import create_tournament_for_event
from league.models import League
from org.models import Organization, OrgUser
from tournament.models import Team, TeamState, Tournament
from tournament.services.recorded_scope import (
    can_manage_recorded_scope,
    can_read_recorded_scope,
)
from tournament.state_types import RecordedScope

MISSING = 987_654


@override_settings(CACHEOPS_ENABLED=False)
class RecordedScopeTests(TestCase):
    def setUp(self) -> None:
        self.org_a = Organization.objects.create(name="Scope A")
        self.org_b = Organization.objects.create(name="Scope B")
        self.league_a = League.objects.create(name="League A", organization=self.org_a)
        self.league_b = League.objects.create(name="League B", organization=self.org_b)
        self.tournament = Tournament.objects.create(
            name="Scoped cup", league=self.league_a, date_played=timezone.now()
        )
        self.captain = CustomUser.objects.create_user(username="scope-captain")
        self.team = Team.objects.create(
            name="Scoped", tournament=self.tournament, captain=self.captain
        )
        self.state = (
            TeamState.objects.filter(team_identity_id=self.team.pk)
            .order_by("-revision")
            .first()
        )
        self.a_staff = self._user("a-staff")
        self.org_a.staff.add(self.a_staff)
        self.b_staff = self._user("b-staff")
        self.org_b.staff.add(self.b_staff)
        self.a_league_staff = self._user("a-league-staff")
        self.league_a.staff.add(self.a_league_staff)
        self.b_league_admin = self._user("b-league-admin")
        self.league_b.admins.add(self.b_league_admin)
        self.site_admin = self._user("site-admin", is_staff=True)
        self.player = self._user("player")

    def _user(self, name: str, **extra: bool) -> CustomUser:
        return CustomUser.objects.create_user(username=name, **extra)

    def _move_tournament(self) -> None:
        self.tournament.league = self.league_b
        self.tournament.save(update_fields=["league"])

    def test_state_records_scope_at_capture(self) -> None:
        self.assertIsNotNone(self.state)
        self.assertEqual(
            self.state.scope,
            RecordedScope(self.org_a.pk, self.league_a.pk, self.tournament.pk),
        )

    def test_matching_public_scope_is_readable_but_not_manageable(self) -> None:
        scope = self.state.scope
        for user in (AnonymousUser(), self.player, self.b_staff):
            self.assertTrue(can_read_recorded_scope(user, scope))
            self.assertFalse(can_manage_recorded_scope(user, scope))
        for user in (self.a_staff, self.a_league_staff, self.site_admin):
            self.assertTrue(can_manage_recorded_scope(user, scope))

    def test_moved_tournament_denies_new_owner_and_public(self) -> None:
        self._move_tournament()
        scope = self.state.scope
        for user in (AnonymousUser(), self.player, self.b_staff, self.b_league_admin):
            self.assertFalse(can_read_recorded_scope(user, scope), user)
        for user in (self.a_staff, self.a_league_staff, self.site_admin):
            self.assertTrue(can_read_recorded_scope(user, scope), user)
            self.assertTrue(can_manage_recorded_scope(user, scope), user)

    def test_moved_league_keeps_recorded_org_and_drops_league_staff(self) -> None:
        self.league_a.organization = self.org_b
        self.league_a.save(update_fields=["organization"])
        scope = self.state.scope
        for user in (AnonymousUser(), self.player, self.b_staff, self.a_league_staff):
            self.assertFalse(can_read_recorded_scope(user, scope), user)
        self.assertTrue(can_read_recorded_scope(self.a_staff, scope))

    def test_deleted_organization_leaves_site_admin_only(self) -> None:
        scope = RecordedScope(MISSING, self.league_a.pk, self.tournament.pk)
        for user in (AnonymousUser(), self.a_staff, self.a_league_staff, self.b_staff):
            self.assertFalse(can_read_recorded_scope(user, scope), user)
        self.assertTrue(can_read_recorded_scope(self.site_admin, scope))

    def test_deleted_league_and_tournament_keep_recorded_org_staff(self) -> None:
        scope = RecordedScope(self.org_a.pk, MISSING, MISSING + 1)
        self.assertTrue(can_read_recorded_scope(self.a_staff, scope))
        for user in (AnonymousUser(), self.player, self.a_league_staff, self.b_staff):
            self.assertFalse(can_read_recorded_scope(user, scope), user)

    def test_orgless_league_staff_and_matching_public(self) -> None:
        league = League.objects.create(name="Independent")
        staff = self._user("independent-staff")
        league.staff.add(staff)
        tournament = Tournament.objects.create(
            name="Independent cup", league=league, date_played=timezone.now()
        )
        scope = RecordedScope(None, league.pk, tournament.pk)
        self.assertTrue(can_manage_recorded_scope(staff, scope))
        self.assertTrue(can_read_recorded_scope(AnonymousUser(), scope))
        self.assertFalse(can_manage_recorded_scope(self.a_staff, scope))
        deleted = RecordedScope(None, MISSING, MISSING + 1)
        for user in (staff, self.a_staff, AnonymousUser()):
            self.assertFalse(can_read_recorded_scope(user, deleted), user)
        self.assertTrue(can_read_recorded_scope(self.site_admin, deleted))

    def test_surviving_tournament_pk_alone_is_insufficient(self) -> None:
        scope = RecordedScope(self.org_b.pk, self.league_b.pk, self.tournament.pk)
        self.assertFalse(can_read_recorded_scope(AnonymousUser(), scope))
        self.assertFalse(can_read_recorded_scope(self.a_staff, scope))
        self.assertTrue(can_read_recorded_scope(self.b_staff, scope))

    def test_loose_team_is_site_staff_only(self) -> None:
        scope = RecordedScope()
        for user in (AnonymousUser(), self.player, self.a_staff, self.b_league_admin):
            self.assertFalse(can_read_recorded_scope(user, scope), user)
        self.assertTrue(can_read_recorded_scope(self.site_admin, scope))
        superuser = self._user("root", is_superuser=True)
        self.assertTrue(can_manage_recorded_scope(superuser, scope))

    def test_leagueless_tournament_uses_matching_tuple(self) -> None:
        tournament = Tournament.objects.create(
            name="No league", date_played=timezone.now()
        )
        scope = RecordedScope(None, None, tournament.pk)
        self.assertTrue(can_read_recorded_scope(AnonymousUser(), scope))
        self.assertFalse(can_manage_recorded_scope(self.a_staff, scope))
        tournament.league = self.league_a
        tournament.save(update_fields=["league"])
        self.assertFalse(can_read_recorded_scope(AnonymousUser(), scope))

    def _depart(self, user: CustomUser, org: Organization) -> None:
        OrgUser.objects.create(
            organization=org,
            user=user,
            is_active=False,
            deactivation_reason="discord_departure",
        )

    def test_departed_league_staff_lose_private_recorded_scope(self) -> None:
        self.league_a.admins.add(self.a_league_staff)
        self._move_tournament()
        scope = self.state.scope
        self._depart(self.a_league_staff, self.org_a)
        self.assertFalse(can_read_recorded_scope(self.a_league_staff, scope))
        self.assertFalse(can_manage_recorded_scope(self.a_league_staff, scope))
        client = APIClient()
        client.force_authenticate(self.a_league_staff)
        url = reverse("team_state_detail", args=[self.state.pk])
        self.assertEqual(client.get(url).status_code, 404)
        OrgUser.objects.filter(user=self.a_league_staff).update(is_active=True)
        self.assertEqual(client.get(url).status_code, 200)

    def test_departed_org_admin_keeps_recorded_scope(self) -> None:
        self.org_a.admins.add(self.a_league_staff)
        self._move_tournament()
        self._depart(self.a_league_staff, self.org_a)
        scope = self.state.scope
        self.assertTrue(can_manage_recorded_scope(self.a_league_staff, scope))
        self.assertTrue(can_read_recorded_scope(self.a_league_staff, scope))


@override_settings(CACHEOPS_ENABLED=False)
class EventOwnedRecordedScopeTests(TestCase):
    def setUp(self) -> None:
        self.event_org = Organization.objects.create(name="Event owner")
        self.other_org = Organization.objects.create(name="Other owner")
        self.other_league = League.objects.create(
            name="Other league", organization=self.other_org
        )
        event = Event.objects.create(
            name="Weekly",
            organization=self.event_org,
            scheduled_at=timezone.now(),
            timezone="UTC",
        )
        self.tournament = create_tournament_for_event(event)
        captain = CustomUser.objects.create_user(username="event-captain")
        self.team = Team.objects.create(
            name="Event team", tournament=self.tournament, captain=captain
        )
        self.state = (
            TeamState.objects.filter(team_identity_id=self.team.pk)
            .order_by("-revision")
            .first()
        )
        self.event_staff = CustomUser.objects.create_user(username="event-staff")
        self.event_org.staff.add(self.event_staff)
        self.other_staff = CustomUser.objects.create_user(username="other-staff")
        self.other_org.staff.add(self.other_staff)
        self.player = CustomUser.objects.create_user(username="event-player")

    def test_records_event_organization_as_scope_and_rating_source(self) -> None:
        self.assertEqual(
            self.state.scope, RecordedScope(self.event_org.pk, None, self.tournament.pk)
        )
        self.assertEqual(
            self.state.payload["rating_context"]["organization_id"], self.event_org.pk
        )

    def test_event_staff_manage_and_public_reads_while_owned(self) -> None:
        scope = self.state.scope
        self.assertTrue(can_manage_recorded_scope(self.event_staff, scope))
        for user in (AnonymousUser(), self.player, self.other_staff):
            self.assertTrue(can_read_recorded_scope(user, scope), user)
            self.assertFalse(can_manage_recorded_scope(user, scope), user)

    def test_deleted_tournament_keeps_event_staff_only(self) -> None:
        scope = self.state.scope
        self.tournament.delete()
        self.assertTrue(can_read_recorded_scope(self.event_staff, scope))
        for user in (AnonymousUser(), self.player, self.other_staff):
            self.assertFalse(can_read_recorded_scope(user, scope), user)

    def test_attached_league_in_other_org_denies_public_and_new_owner(self) -> None:
        scope = self.state.scope
        self.tournament.league = self.other_league
        self.tournament.save(update_fields=["league"])
        for user in (AnonymousUser(), self.player, self.other_staff):
            self.assertFalse(can_read_recorded_scope(user, scope), user)
        self.assertTrue(can_manage_recorded_scope(self.event_staff, scope))
