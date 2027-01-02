from datetime import time, timedelta
from typing import Any

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone as tz
from rest_framework.test import APIClient

from common.cache_utils import invalidate_obj
from events.constants import RepeatFrequency, SignupStatus
from events.models import EventRepeater, EventRosterSeat, EventSignup, OrgEventDefaults
from events.rosters.materialize import materialize_rosters
from events.rosters.schemas import EventRosterOut
from events.schemas import EventSignupSchema, EventTaskSchema
from events.serializers import EventSerializer
from events.tests.base import EventTestCase

TEMPLATE: dict[str, Any] = {
    "rosters": [
        {
            "key": "a",
            "name": "A",
            "capacity": 4,
            "special_seats": [{"kind": "reserved", "count": 1}],
        },
        {"key": "b", "name": "B", "capacity": 3},
    ]
}
BAD_TEMPLATE: dict[str, Any] = {
    "rosters": [
        {
            "key": "a",
            "name": "A",
            "capacity": 1,
            "special_seats": [{"kind": "captain", "count": 2}],
        }
    ]
}


class RosterApiTests(EventTestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def _create(self, **body: Any) -> Any:
        return self.client.post(
            "/api/events/",
            {
                "organization": self.org.pk,
                "name": "Roster API",
                "scheduled_at": (tz.now() + timedelta(days=4)).isoformat(),
                **body,
            },
            format="json",
        )

    def test_invalid_template_is_a_field_error(self) -> None:
        resp = self._create(roster_template=BAD_TEMPLATE)
        self.assertEqual(resp.status_code, 400)
        errors = resp.json()["roster_template"]
        self.assertIn("exceed capacity", " ".join(errors))

    def test_invalid_template_rejected_on_series_and_defaults(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Series",
            frequency=RepeatFrequency.WEEKLY,
            day_of_week=2,
            time_of_day=time(19, 0),
            starts_at=tz.now().date(),
            created_by=self.admin,
        )
        resp = self.client.patch(
            f"/api/events/repeaters/{repeater.pk}/",
            {"roster_template": BAD_TEMPLATE},
            format="json",
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("roster_template", resp.json())

        defaults = OrgEventDefaults.objects.create(organization=self.org)
        resp = self.client.patch(
            f"/api/events/defaults/{defaults.pk}/",
            {"roster_template": {"rosters": []}},
            format="json",
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("roster_template", resp.json())

    def test_template_and_rosters_round_trip(self) -> None:
        resp = self._create(roster_template=TEMPLATE, maybe_placement="fill_list")
        self.assertEqual(resp.status_code, 201, resp.content)
        detail = self.client.get(f"/api/events/{resp.json()['id']}/").json()
        self.assertEqual(detail["maybe_placement"], "fill_list")
        self.assertEqual(detail["roster_template"]["rosters"][0]["gates"], [])
        rosters = [EventRosterOut.model_validate(r) for r in detail["rosters"]]
        self.assertEqual([(r.key, r.capacity) for r in rosters], [("a", 4), ("b", 3)])
        self.assertEqual([s.kind for s in rosters[0].seats], ["reserved"])

    def test_detail_roster_queries_do_not_grow(self) -> None:
        materialize_rosters(self.event)

        def queries() -> int:
            invalidate_obj(self.event)
            with CaptureQueriesContext(connection) as ctx:
                resp = self.client.get(f"/api/events/{self.event.pk}/")
            self.assertEqual(resp.status_code, 200)
            return len(ctx.captured_queries)

        baseline = queries()
        self.event.roster_template = TEMPLATE
        self.event.save()
        materialize_rosters(self.event)
        roster = self.event.rosters.nocache().get(key="b")
        EventRosterSeat.objects.create(roster=roster, kind="held")
        self.assertEqual(queries(), baseline)

    def test_detail_cache_follows_roster_changes(self) -> None:
        materialize_rosters(self.event)
        url = f"/api/events/{self.event.pk}/"
        self.assertEqual(self.client.get(url).json()["rosters"][0]["seats"], [])
        roster = self.event.rosters.nocache().get()
        EventRosterSeat.objects.create(roster=roster, kind="held")
        self.assertEqual(
            [s["kind"] for s in self.client.get(url).json()["rosters"][0]["seats"]],
            ["held"],
        )
        roster.capacity = 99
        roster.save()
        self.assertEqual(self.client.get(url).json()["rosters"][0]["capacity"], 99)

    def test_task_schema_reads_rosters(self) -> None:
        materialize_rosters(self.event)
        parsed = EventTaskSchema.model_validate(EventSerializer(self.event).data)
        self.assertEqual([r.key for r in parsed.rosters], ["main"])
        self.assertEqual(parsed.maybe_placement, "separate")

    def test_signup_exposes_placement_fields(self) -> None:
        EventSignup.objects.create(
            event=self.event, user=self.user, status=SignupStatus.RSVP
        )
        resp = self.client.get(f"/api/events/signups/?event={self.event.pk}")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        rows = body["results"] if isinstance(body, dict) else body
        parsed = EventSignupSchema.model_validate(rows[0])
        self.assertEqual(parsed.placement, "none")
        self.assertIsNone(parsed.roster)
        self.assertIn("placement_locked", rows[0])
