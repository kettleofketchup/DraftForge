"""Internal event state-transition and repeater endpoints."""

import datetime

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from events.models import Event, EventRepeater
from org.models import Organization

TOKEN = "test-internal-token"
HEADERS = {"HTTP_X_INTERNAL_TOKEN": TOKEN}


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class EventStateTransitionEndpointTest(TestCase):
    def test_transition_state(self) -> None:
        org = Organization.objects.create(name="Transition Test Org")
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="Transition Test",
            state="upcoming",
        )
        c = APIClient()
        resp = c.post(
            f"/api/internal/events/{event.pk}/transition/",
            {"state": "signups_open"},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["state"], "signups_open")

    def test_transition_from_closed_state_returns_400(self) -> None:
        org = Organization.objects.create(name="Closed Transition Org")
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="Closed Transition Test",
            state="cancelled",
        )
        c = APIClient()
        resp = c.post(
            f"/api/internal/events/{event.pk}/transition/",
            {"state": "signups_open"},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        event.refresh_from_db()
        self.assertEqual(event.state, "cancelled")

    def test_transition_missing_state(self) -> None:
        org = Organization.objects.create(name="Missing State Org")
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="Missing State Test",
            state="upcoming",
        )
        c = APIClient()
        resp = c.post(
            f"/api/internal/events/{event.pk}/transition/",
            {},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 400)


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class RepeaterEndpointTest(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Repeater Test Org")
        self.admin = CustomUser.objects.create_user(
            username="repeater_admin", password="pass"
        )
        self.client = APIClient()
        self.client.credentials(**HEADERS)

    def test_get_active_repeaters(self) -> None:
        EventRepeater.objects.create(
            organization=self.org,
            name="Weekly Inhouse",
            is_active=True,
            frequency="weekly",
            day_of_week=3,
            time_of_day="20:00:00",
            starts_at="2026-01-01",
            generate_days_ahead=7,
            created_by=self.admin,
        )
        EventRepeater.objects.create(
            organization=self.org,
            name="Inactive",
            is_active=False,
            frequency="weekly",
            day_of_week=5,
            time_of_day="20:00:00",
            starts_at="2026-01-01",
            generate_days_ahead=7,
            created_by=self.admin,
        )
        resp = self.client.get("/api/internal/repeaters/active/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["name"], "Weekly Inhouse")
        self.assertIn("pk", data[0])

    def test_generate_events_for_repeater(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Generate Test",
            is_active=True,
            frequency="daily",
            time_of_day="20:00:00",
            starts_at=datetime.date.today(),
            generate_days_ahead=3,
            created_by=self.admin,
        )
        resp = self.client.post(f"/api/internal/repeaters/{repeater.pk}/generate/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("created_count", data)
        self.assertGreaterEqual(data["created_count"], 0)

    def test_generate_events_for_nonexistent_repeater(self) -> None:
        resp = self.client.post("/api/internal/repeaters/99999/generate/")
        self.assertEqual(resp.status_code, 404)
