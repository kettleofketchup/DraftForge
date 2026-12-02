import json
import uuid

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from app.models import CustomUser
from common.game import GameType
from events.models import Event
from events.tournament_sync import create_tournament_for_event
from league.models import League
from org.models import Organization, OrgUser, OrgUserGameMmr
from tournament.models import Team, TeamLog, TeamState, Tournament
from tournament.models.team_log import TeamLogAction, TeamLogVia
from tournament.serializers.team_state import serialize_team_states

ENVELOPE_KEYS = {
    "id",
    "team_identity_id",
    "revision",
    "schema_version",
    "recorded_at",
    "origin",
    "view_mode",
    "payload",
    "people",
}
FORBIDDEN_KEYS = {"reason", "actor", "actor_id", "override_rules", "details", "via"}


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        found = set(value)
        for item in value.values():
            found |= _keys(item)
        return found
    if isinstance(value, list):
        return set().union(*(_keys(item) for item in value)) if value else set()
    return set()


def _latest(team: Team) -> TeamState:
    state = (
        TeamState.objects.filter(team_identity_id=team.pk).order_by("-revision").first()
    )
    assert state is not None
    return state


@override_settings(CACHEOPS_ENABLED=False)
class TeamStateApiTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.org_a = Organization.objects.create(name="Api A")
        self.org_b = Organization.objects.create(name="Api B")
        self.league_a = League.objects.create(
            name="Api league A", organization=self.org_a
        )
        self.league_b = League.objects.create(
            name="Api league B", organization=self.org_b
        )
        self.tournament = Tournament.objects.create(
            name="Api cup", league=self.league_a, date_played=timezone.now()
        )
        self.captain = CustomUser.objects.create_user(username="api-captain")
        self.member = CustomUser.objects.create_user(username="api-member")
        org_user = OrgUser.objects.create(user=self.member, organization=self.org_a)
        OrgUserGameMmr.objects.create(
            org_user=org_user, game_type=GameType.DOTA2, mmr=3200
        )
        self.team = Team.objects.create(
            name="Api team", tournament=self.tournament, captain=self.captain
        )
        self.team.members.add(self.captain, self.member)
        self.state = _latest(self.team)
        self.a_staff = CustomUser.objects.create_user(username="api-a-staff")
        self.org_a.staff.add(self.a_staff)
        self.b_staff = CustomUser.objects.create_user(username="api-b-staff")
        self.org_b.staff.add(self.b_staff)

    def _get(self, state_id: object, user: CustomUser | None = None) -> object:
        self.client.force_authenticate(user)
        return self.client.get(f"/api/team-states/{state_id}/")

    def test_public_envelope_is_allowlisted(self) -> None:
        response = self._get(self.state.pk)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), ENVELOPE_KEYS)
        self.assertEqual(body["id"], str(self.state.pk))
        self.assertEqual(body["view_mode"], "pinned")
        self.assertEqual(body["payload"], self.state.payload)
        self.assertEqual(body["payload"]["total_draft_mmr"], 3200)
        self.assertFalse(_keys(body) & FORBIDDEN_KEYS)
        person = body["people"][str(self.member.pk)]
        self.assertEqual(person["pk"], self.member.pk)
        self.assertEqual(person["username"], "api-member")
        self.assertTrue(person["available"])
        self.assertNotIn("email", person)
        self.assertNotIn("immutable", response.get("Cache-Control", ""))
        self.assertIn("no-cache", response["Cache-Control"])

    def test_missing_and_inaccessible_states_are_indistinguishable(self) -> None:
        self.tournament.league = self.league_b
        self.tournament.save(update_fields=["league"])
        missing = self._get(uuid.uuid4())
        hidden = self._get(self.state.pk)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(hidden.status_code, 404)
        self.assertEqual(missing.json(), hidden.json())
        self.assertEqual(self._get(self.state.pk, self.b_staff).status_code, 404)
        self.assertEqual(self._get(self.state.pk, self.a_staff).status_code, 200)

    def test_malformed_identifier_is_not_found(self) -> None:
        self.assertEqual(
            self.client.get("/api/team-states/not-a-uuid/").status_code, 404
        )

    def test_people_are_current_and_state_is_unchanged(self) -> None:
        states = TeamState.objects.count()
        self.member.nickname = "Renamed later"
        self.member.avatar = "newhash"
        body = self._get(self.state.pk).json()
        person = body["people"][str(self.member.pk)]
        self.assertEqual(person["nickname"], "Renamed later")
        self.assertEqual(person["avatar"], "newhash")
        self.assertEqual(TeamState.objects.count(), states)
        self.assertEqual(body["payload"], self.state.payload)

    def test_hydration_creates_no_org_memberships(self) -> None:
        before = OrgUser.objects.count()
        self.assertEqual(self._get(self.state.pk).status_code, 200)
        self.assertEqual(OrgUser.objects.count(), before)
        self.assertFalse(
            OrgUser.objects.filter(user=self.captain, organization=self.org_a).exists()
        )

    def test_deleted_person_keeps_frozen_slot_and_rating(self) -> None:
        member_id = self.member.pk
        self.member.delete()
        body = self._get(self.state.pk, self.a_staff).json()
        self.assertIn(member_id, body["payload"]["member_ids"])
        self.assertEqual(body["payload"]["draft_mmr_by_user_id"][str(member_id)], 3200)
        self.assertEqual(
            body["people"][str(member_id)], {"pk": member_id, "available": False}
        )

    def test_hydration_query_count_is_fixed_by_batch(self) -> None:
        request = Request(APIRequestFactory().get("/"))

        def build(count: int) -> list[TeamState]:
            teams = []
            for index in range(count):
                captain = CustomUser.objects.create_user(
                    username=f"batch-{count}-{index}"
                )
                team = Team.objects.create(
                    name=f"Batch {count} {index}",
                    tournament=self.tournament,
                    captain=captain,
                )
                team.members.add(captain)
                teams.append(team)
            return [_latest(team) for team in teams]

        small, large = build(2), build(20)
        with CaptureQueriesContext(connection) as few:
            small_data = serialize_team_states(small, request=request)
        with CaptureQueriesContext(connection) as many:
            large_data = serialize_team_states(large, request=request)
        self.assertEqual(len(few.captured_queries), len(many.captured_queries))
        self.assertLessEqual(len(many.captured_queries), 1)
        self.assertEqual(len(small_data["states"]), 2)
        self.assertEqual(len(large_data["people"]), 20)
        self.assertFalse(_keys(json.loads(json.dumps(large_data))) & FORBIDDEN_KEYS)


@override_settings(CACHEOPS_ENABLED=False)
class EventOwnedTeamStateApiTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.event_org = Organization.objects.create(name="Api event owner")
        self.other_org = Organization.objects.create(name="Api other owner")
        self.other_league = League.objects.create(
            name="Api other league", organization=self.other_org
        )
        event = Event.objects.create(
            name="Api weekly",
            organization=self.event_org,
            scheduled_at=timezone.now(),
            timezone="UTC",
        )
        self.tournament = create_tournament_for_event(event)
        captain = CustomUser.objects.create_user(username="api-event-captain")
        team = Team.objects.create(
            name="Api event team", tournament=self.tournament, captain=captain
        )
        self.state = _latest(team)
        self.event_staff = CustomUser.objects.create_user(username="api-event-staff")
        self.event_org.staff.add(self.event_staff)
        self.other_staff = CustomUser.objects.create_user(username="api-other-staff")
        self.other_org.staff.add(self.other_staff)

    def _status(self, user: CustomUser | None) -> int:
        self.client.force_authenticate(user)
        return self.client.get(f"/api/team-states/{self.state.pk}/").status_code

    def test_owned_event_tournament_state_is_public(self) -> None:
        self.assertEqual(self.state.organization_id, self.event_org.pk)
        self.assertEqual(self._status(None), 200)

    def test_deleted_tournament_is_event_staff_only(self) -> None:
        self.tournament.delete()
        self.assertEqual(self._status(self.event_staff), 200)
        self.assertEqual(self._status(self.other_staff), 404)
        self.assertEqual(self._status(None), 404)

    def test_league_attached_elsewhere_denies_public_and_new_owner(self) -> None:
        self.tournament.league = self.other_league
        self.tournament.save(update_fields=["league"])
        self.assertEqual(self._status(None), 404)
        self.assertEqual(self._status(self.other_staff), 404)
        self.assertEqual(self._status(self.event_staff), 200)


@override_settings(CACHEOPS_ENABLED=False)
class TeamHistoryStateReferenceTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.admin = CustomUser.objects.create_user(
            username="history-admin", is_staff=True
        )
        self.client.force_authenticate(self.admin)
        self.captain = CustomUser.objects.create_user(username="history-captain")
        self.team = Team.objects.create(name="History", captain=self.captain)

    def test_old_logs_expose_null_links_and_unavailable_label(self) -> None:
        TeamLog.objects.create(
            team=self.team,
            team_snapshot_id=self.team.pk,
            team_name=self.team.name,
            action=TeamLogAction.RENAME,
            via=TeamLogVia.WEB,
            details={"before": {"name": "Old"}, "after": {"name": "History"}},
        )
        rows = self.client.get(f"/api/teams/{self.team.pk}/history/").json()["results"]
        legacy = next(row for row in rows if row["action"] == "rename")
        self.assertIsNone(legacy["before_state_id"])
        self.assertIsNone(legacy["after_state_id"])
        self.assertEqual(legacy["state_availability"], "unavailable_pre_capture")
        recorded = next(row for row in rows if row["action"] == "creation")
        self.assertEqual(recorded["after_state_id"], str(_latest(self.team).pk))
        self.assertEqual(recorded["state_availability"], "recorded")
