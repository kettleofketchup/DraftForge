from datetime import datetime, timedelta
from typing import Any

from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from common.internal_api.auth import InternalServiceUser
from events.constants import EventState, SignupStatus
from events.managed import managed_events_payload
from events.models import Event, EventSignup
from events.permissions import has_event_staff_access
from events.tests.base import EventTestCase
from league.models import League
from org.feature_keys import FeatureKey
from org.models import Organization, OrgFeature, OrgUser
from user.tests.test_cacheops_integration import _redis_reachable

URL = "/api/events/managed/"
NOT_STARTED = (EventState.UPCOMING, EventState.SIGNUPS_OPEN, EventState.ROLL_CALL)


@override_settings(CACHEOPS_ENABLED=False)
class ManagedEventsScopeTest(EventTestCase):
    org_admin: CustomUser
    org_staff: CustomUser
    league_admin: CustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.org_admin = CustomUser.objects.create_user(username="managed_org_admin")
        cls.org_staff = CustomUser.objects.create_user(username="managed_org_staff")
        cls.league_admin = CustomUser.objects.create_user(
            username="managed_league_admin"
        )
        cls.org.admins.add(cls.org_admin)
        cls.org.staff.add(cls.org_staff)
        cls.league.admins.add(cls.league_admin)

    def client_for(self, user: Any) -> APIClient:
        client = APIClient()
        client.force_authenticate(user)
        return client

    def managed(self, user: Any) -> dict[str, Any]:
        response = self.client_for(user).get(URL)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def ids(self, user: Any) -> set[int]:
        return {row["id"] for row in self.managed(user)["events"]}

    def row(self, user: Any, event: Event) -> dict[str, Any]:
        rows = {row["id"]: row for row in self.managed(user)["events"]}
        return rows[event.pk]

    def staff_roles(self) -> dict[str, CustomUser]:
        return {
            "owner": self.admin,
            "org admin": self.org_admin,
            "org staff": self.org_staff,
            "league admin": self.league_admin,
            "league staff": self.league_staff,
        }

    def other_org(self, name: str = "Other Org") -> Organization:
        return Organization.objects.create(name=name, owner=self.unrelated_user)

    def depart(self, user: CustomUser) -> None:
        OrgUser.objects.update_or_create(
            user=user, organization=self.org, defaults={"is_active": False}
        )

    def test_roles_that_see_the_event(self) -> None:
        for role, user in self.staff_roles().items():
            with self.subTest(role):
                data = self.managed(user)
                self.assertTrue(data["has_role"])
                self.assertEqual(data["viewer_pk"], user.pk)
                self.assertEqual([r["id"] for r in data["events"]], [self.event.pk])
                self.assertFalse(data["has_more"])

    def test_row_fields(self) -> None:
        row = self.row(self.admin, self.event)
        self.assertEqual(
            set(row),
            {
                "id",
                "organization",
                "organization_name",
                "name",
                "state",
                "scheduled_at",
                "ends_at",
                "signups_open_at",
                "tournament",
                "signup_count",
                "confirmed_count",
                "pending_count",
                "is_overdue",
                "user_can_edit",
                "user_can_manage_event_staff",
                "completion_awards_points",
            },
        )
        self.assertEqual(row["organization"], self.org.pk)
        self.assertEqual(row["organization_name"], "Event Test Org")

    def test_roles_that_see_nothing(self) -> None:
        member, promoter, host, helper = (self.make_user() for _ in range(4))
        self.org.promoters.add(promoter)
        self.event.host = host
        self.event.save()
        self.event.helpers.add(helper)
        users = {
            "member": member,
            "promoter": promoter,
            "host": host,
            "helper": helper,
            "unrelated": self.unrelated_user,
        }
        for role, user in users.items():
            with self.subTest(role):
                data = self.managed(user)
                self.assertFalse(data["has_role"])
                self.assertEqual(data["events"], [])
                self.assertEqual(data["create_organizations"], [])

    def test_site_admin_needs_a_real_role(self) -> None:
        site_admin = CustomUser.objects.create_superuser(
            username="managed_superuser", password="testpass"
        )
        self.assertFalse(self.managed(site_admin)["has_role"])
        self.assertEqual(self.ids(site_admin), set())

        other = self.other_org()
        other.staff.add(site_admin)
        event = self.make_event(organization=other)
        self.assertEqual(self.ids(site_admin), {event.pk})
        row = self.row(site_admin, event)
        self.assertTrue(row["user_can_edit"])
        self.assertTrue(row["user_can_manage_event_staff"])

    def test_departed_staff_excluded(self) -> None:
        for user in (self.org_staff, self.league_admin, self.league_staff):
            with self.subTest(user.username):
                self.depart(user)
                data = self.managed(user)
                self.assertFalse(data["has_role"])
                self.assertEqual(data["events"], [])

    def test_departed_owner_and_admin_kept(self) -> None:
        for user in (self.admin, self.org_admin):
            with self.subTest(user.username):
                self.depart(user)
                self.assertEqual(self.ids(user), {self.event.pk})

    def test_league_role_ignored_for_event_org_the_viewer_left(self) -> None:
        orgless = League.objects.create(name="Org-less League")
        orgless.staff.add(self.league_staff)
        event = self.make_event(tournament_league=orgless)
        self.assertIn(event.pk, self.ids(self.league_staff))
        self.depart(self.league_staff)
        data = self.managed(self.league_staff)
        self.assertTrue(data["has_role"])
        self.assertEqual(data["events"], [])

    def test_league_staff_scoped_to_league(self) -> None:
        other_league = League.objects.create(name="Other League", organization=self.org)
        self.make_event()
        self.make_event(tournament_league=other_league)
        self.assertEqual(self.ids(self.league_staff), {self.event.pk})

    def test_listed_events_pass_staff_access(self) -> None:
        self.make_event()
        for role, user in self.staff_roles().items():
            with self.subTest(role):
                ids = self.ids(user)
                self.assertTrue(ids)
                for event in Event.objects.filter(pk__in=ids):
                    self.assertTrue(has_event_staff_access(user, event))

    def test_flags_match_endpoints(self) -> None:
        cases = (
            (self.org_admin, True, True),
            (self.org_staff, True, False),
            (self.league_staff, False, False),
        )
        for user, can_edit, can_complete in cases:
            with self.subTest(user.username):
                event = self.make_event(
                    state=EventState.ROLL_CALL, tournament_league=self.league
                )
                row = self.row(user, event)
                self.assertIs(row["user_can_edit"], can_edit)
                self.assertIs(row["user_can_manage_event_staff"], can_complete)
                client = self.client_for(user)
                patched = client.patch(
                    f"/api/events/{event.pk}/", {"name": "Renamed"}, format="json"
                )
                self.assertEqual(patched.status_code, 200 if can_edit else 403)
                completed = client.post(f"/api/events/{event.pk}/complete/")
                self.assertEqual(completed.status_code, 200 if can_complete else 403)

    def test_closed_states_excluded(self) -> None:
        by_state = {
            state: self.make_event(state=state).pk for state in EventState.values
        }
        listed = self.ids(self.admin) - {self.event.pk}
        active = (*NOT_STARTED, EventState.IN_PROGRESS)
        self.assertEqual(listed, {by_state[state] for state in active})

    def test_pending_count(self) -> None:
        statuses = [
            SignupStatus.PENDING_APPROVAL,
            SignupStatus.RSVP,
            SignupStatus.RSVP,
            SignupStatus.CONFIRMED,
            SignupStatus.WAITLISTED,
            SignupStatus.TENTATIVE,
        ]
        users = [self.make_user() for _ in statuses]
        cases = (
            (EventState.SIGNUPS_OPEN, True, 1),
            (EventState.SIGNUPS_OPEN, False, 3),
            (EventState.IN_PROGRESS, False, 0),
        )
        for state, auto_approve, expected in cases:
            with self.subTest(state=state, auto_approve=auto_approve):
                event = self.make_event(state=state, auto_approve=auto_approve)
                EventSignup.objects.bulk_create(
                    EventSignup(event=event, user=user, status=status)
                    for user, status in zip(users, statuses, strict=True)
                )
                row = self.row(self.admin, event)
                self.assertEqual(row["pending_count"], expected)
                detail = (
                    self.client_for(self.admin).get(f"/api/events/{event.pk}/").json()
                )
                self.assertEqual(row["confirmed_count"], 1)
                for field in ("signup_count", "confirmed_count"):
                    self.assertEqual(row[field], detail[field])

    def test_is_overdue(self) -> None:
        now = timezone.now()
        minute = timedelta(minutes=1)
        cases: list[tuple[dict[str, Any], bool]] = []
        for state in NOT_STARTED:
            cases.append(({"state": state, "scheduled_at": now - minute}, True))
            cases.append(({"state": state, "scheduled_at": now + minute}, False))
        for ends_at, expected in (
            (now - minute, True),
            (now + minute, False),
            (None, False),
        ):
            fields = {
                "state": EventState.IN_PROGRESS,
                "scheduled_at": now - timedelta(hours=3),
                "ends_at": ends_at,
            }
            cases.append((fields, expected))
        for fields, expected in cases:
            with self.subTest(**fields):
                event = self.make_event(**fields)
                rows = managed_events_payload(self.admin, now)["events"]
                row = next(r for r in rows if r["id"] == event.pk)
                self.assertIs(row["is_overdue"], expected)
                event.delete()

    def test_signups_open_at(self) -> None:
        opens = timezone.now() + timedelta(days=1)
        timed = self.make_event(state=EventState.UPCOMING, signups_open_at=opens)
        untimed = self.make_event(state=EventState.UPCOMING)
        now = timezone.now()
        rows = {r["id"]: r for r in managed_events_payload(self.admin, now)["events"]}
        self.assertIsNotNone(rows[timed.pk]["signups_open_at"])
        self.assertEqual(
            self.row(self.admin, timed)["signups_open_at"],
            self.client_for(self.admin)
            .get(f"/api/events/{timed.pk}/")
            .json()["signups_open_at"],
        )
        self.assertIsNone(rows[untimed.pk]["signups_open_at"])

    def test_completion_awards_points(self) -> None:
        def awards() -> bool:
            return self.row(self.admin, self.event)["completion_awards_points"]

        self.assertIs(awards(), False)
        feature = OrgFeature.objects.create(
            organization=self.org, feature=FeatureKey.CONTRIBUTIONS, enabled=False
        )
        OrgFeature.objects.create(
            organization=self.org, feature=FeatureKey.CONDUCT, enabled=True
        )
        self.assertIs(awards(), False)
        feature.enabled = True
        feature.save()
        self.assertIs(awards(), True)

    def test_list_organization(self) -> None:
        self.assertEqual(self.managed(self.org_staff)["list_organization"], self.org.pk)
        self.assertEqual(
            self.managed(self.league_staff)["list_organization"], self.org.pk
        )

        orgless = League.objects.create(name="Org-less League")
        orgless.staff.add(self.org_staff)
        self.assertIsNone(self.managed(self.org_staff)["list_organization"])

        self.other_org().staff.add(self.org_admin)
        self.assertIsNone(self.managed(self.org_admin)["list_organization"])

    def test_create_organizations(self) -> None:
        first = self.other_org("A First Org")
        first.staff.add(self.org_staff)
        self.assertEqual(
            self.managed(self.org_staff)["create_organizations"],
            [
                {"id": first.pk, "name": "A First Org"},
                {"id": self.org.pk, "name": "Event Test Org"},
            ],
        )
        self.assertEqual(self.managed(self.league_staff)["create_organizations"], [])

    def test_create_organizations_capped(self) -> None:
        staff = CustomUser.objects.create_user(username="managed_many_orgs")
        orgs = [self.other_org(f"Capped Org {n:02}") for n in range(51)]
        for org in orgs:
            org.staff.add(staff)
        event = self.make_event(organization=orgs[-1])
        data = self.managed(staff)
        self.assertEqual(
            [o["id"] for o in data["create_organizations"]], [o.pk for o in orgs[:50]]
        )
        self.assertEqual([r["id"] for r in data["events"]], [event.pk])

    def test_anonymous_rejected(self) -> None:
        self.assertIn(APIClient().get(URL).status_code, (401, 403))

    def test_read_only(self) -> None:
        client = self.client_for(self.admin)
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method):
                self.assertEqual(getattr(client, method)(URL).status_code, 405)

    def test_internal_principal_gets_empty_payload(self) -> None:
        user = InternalServiceUser()
        data = self.managed(user)
        self.assertFalse(data["has_role"])
        self.assertEqual(data["events"], [])
        with self.assertNumQueries(0):
            managed_events_payload(user, timezone.now())

    def test_response_not_cacheable(self) -> None:
        header = self.client_for(self.admin).get(URL)["Cache-Control"]
        self.assertIn("private", header)
        self.assertIn("no-store", header)


@override_settings(CACHEOPS_ENABLED=False)
class ManagedEventsOrderTest(EventTestCase):
    now: datetime

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.event.delete()
        cls.now = timezone.now()

    def add(
        self,
        state: EventState,
        starts_in: timedelta,
        *,
        pending: bool = False,
        **fields: Any,
    ) -> int:
        event = self.make_event(
            state=state, scheduled_at=self.now + starts_in, **fields
        )
        if pending:
            EventSignup.objects.create(
                event=event,
                user=self.make_user(),
                status=SignupStatus.PENDING_APPROVAL,
            )
        return event.pk

    def payload(self) -> dict[str, Any]:
        return managed_events_payload(self.admin, self.now)

    def listed(self) -> list[int]:
        return [row["id"] for row in self.payload()["events"]]

    def test_tier_order(self) -> None:
        other = self.add(EventState.UPCOMING, timedelta(days=2))
        pending = self.add(EventState.SIGNUPS_OPEN, timedelta(days=5), pending=True)
        late_roll_call = self.add(EventState.ROLL_CALL, -timedelta(hours=30))
        today = self.add(EventState.UPCOMING, timedelta(hours=3))
        self.assertEqual(self.listed(), [today, late_roll_call, pending, other])

    def test_tonight_survives_pending_competitors(self) -> None:
        for days in range(3, 8):
            self.add(EventState.SIGNUPS_OPEN, timedelta(days=days), pending=True)
        tonight = self.add(EventState.UPCOMING, timedelta(hours=4))
        self.assertEqual(self.listed()[0], tonight)

    def test_tonight_survives_long_running(self) -> None:
        for _ in range(5):
            self.add(EventState.IN_PROGRESS, -timedelta(days=10))
        tonight = self.add(EventState.UPCOMING, timedelta(hours=4))
        self.assertEqual(self.listed()[0], tonight)

    def test_tonight_survives_multi_day_signups(self) -> None:
        for _ in range(5):
            self.add(
                EventState.SIGNUPS_OPEN,
                -timedelta(days=3),
                ends_at=self.now + timedelta(days=10),
            )
        tonight = self.add(EventState.UPCOMING, timedelta(hours=4))
        self.assertEqual(self.listed()[0], tonight)

    def test_due_soon_beats_day_old(self) -> None:
        late = self.add(EventState.SIGNUPS_OPEN, -timedelta(hours=20))
        soon = self.add(EventState.UPCOMING, timedelta(hours=1))
        self.assertEqual(self.listed(), [soon, late])

    def test_past_end_ranks_in_tier_one(self) -> None:
        pending = self.add(EventState.SIGNUPS_OPEN, timedelta(days=2), pending=True)
        ended = self.add(
            EventState.IN_PROGRESS,
            -timedelta(days=5),
            ends_at=self.now - timedelta(hours=1),
        )
        self.assertEqual(self.listed(), [ended, pending])

    def test_just_started_ranks_in_tier_one(self) -> None:
        pending = self.add(EventState.SIGNUPS_OPEN, timedelta(days=2), pending=True)
        long_running = self.add(EventState.IN_PROGRESS, -timedelta(hours=25))
        started = self.add(EventState.IN_PROGRESS, -timedelta(hours=23))
        self.assertEqual(self.listed(), [started, pending, long_running])

    def test_same_distance_breaks_by_pk(self) -> None:
        pks = [self.add(EventState.UPCOMING, timedelta(hours=2)) for _ in range(3)]
        self.assertEqual(self.listed(), sorted(pks))

    def test_cap_and_has_more(self) -> None:
        pks = [
            self.add(EventState.UPCOMING, timedelta(hours=hours))
            for hours in range(1, 6)
        ]
        data = self.payload()
        self.assertEqual([row["id"] for row in data["events"]], pks)
        self.assertIs(data["has_more"], False)

        self.add(EventState.UPCOMING, timedelta(hours=6))
        data = self.payload()
        self.assertEqual([row["id"] for row in data["events"]], pks)
        self.assertIs(data["has_more"], True)

    def test_query_count_constant(self) -> None:
        self.add(EventState.UPCOMING, timedelta(hours=1))
        with self.assertNumQueries(3):
            self.assertEqual(len(self.payload()["events"]), 1)
        for n in range(4):
            org = Organization.objects.create(name=f"Query Org {n}", owner=self.admin)
            self.add(EventState.UPCOMING, timedelta(hours=2), organization=org)
        with self.assertNumQueries(3):
            self.assertEqual(len(self.payload()["events"]), 5)


class ManagedEventsCacheTest(TransactionTestCase):
    """Real commits with cacheops on, so a cached read would show up as stale."""

    _redis_ok: bool

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._redis_ok = _redis_reachable()

    def setUp(self) -> None:
        if not self._redis_ok:
            self.skipTest("Cacheops Redis not reachable")
        self.owner = CustomUser.objects.create_user(username="mect_owner")

    def staffed_org(self, name: str) -> tuple[CustomUser, Organization, Event]:
        user = CustomUser.objects.create_user(username=f"mect_{name}")
        org = Organization.objects.create(name=f"MECT {name}", owner=self.owner)
        org.staff.add(user)
        event = Event.objects.create(
            organization=org,
            name=f"MECT {name} Event",
            scheduled_at=timezone.now() + timedelta(days=3),
        )
        return user, org, event

    def managed(self, user: CustomUser) -> dict[str, Any]:
        client = APIClient()
        client.force_authenticate(user)
        response = client.get(URL)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_two_users_get_their_own_lists(self) -> None:
        for user, org, event in (self.staffed_org("a"), self.staffed_org("b")):
            data = self.managed(user)
            self.assertEqual(data["viewer_pk"], user.pk)
            self.assertEqual([row["id"] for row in data["events"]], [event.pk])
            self.assertEqual(data["list_organization"], org.pk)

    def test_role_change_shows_on_next_request(self) -> None:
        user, org, event = self.staffed_org("a")
        self.assertTrue(self.managed(user)["has_role"])
        org.staff.remove(user)
        data = self.managed(user)
        self.assertFalse(data["has_role"])
        self.assertEqual(data["events"], [])
        org.staff.add(user)
        data = self.managed(user)
        self.assertTrue(data["has_role"])
        self.assertEqual([row["id"] for row in data["events"]], [event.pk])
