from datetime import date, time
from unittest.mock import patch

from django.test import override_settings

from events.constants import RepeatFrequency
from events.models import Event, EventRepeater
from events.tests.base import EventTestCase
from lobby.tests.helpers import TOKEN, internal_api_bridge

PATCH_TODAY = "events.repeater._today"


class GenerateUpcomingEventsTaskTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_settings(INTERNAL_SERVICE_TOKEN=TOKEN))
        self.enterContext(internal_api_bridge())

    @patch(PATCH_TODAY, return_value=date(2026, 3, 2))
    def test_task_generates_events(self, mock_today):
        from events.tasks import generate_upcoming_events

        EventRepeater.objects.create(
            organization=self.org,
            name="Daily",
            frequency=RepeatFrequency.DAILY,
            time_of_day=time(19, 0),
            starts_at=date(2026, 3, 1),
            generate_days_ahead=3,
            is_active=True,
            created_by=self.admin,
            tournament_name="Daily",
            tournament_league=self.league,
        )
        Event.objects.all().delete()  # saving a repeater generates its events
        result = generate_upcoming_events()
        self.assertIn("from 1 repeaters", result)
        self.assertTrue(Event.objects.exists())

    @patch(PATCH_TODAY, return_value=date(2026, 3, 2))
    def test_task_idempotent(self, mock_today):
        from events.tasks import generate_upcoming_events

        EventRepeater.objects.create(
            organization=self.org,
            name="Daily",
            frequency=RepeatFrequency.DAILY,
            time_of_day=time(19, 0),
            starts_at=date(2026, 3, 1),
            generate_days_ahead=3,
            is_active=True,
            created_by=self.admin,
            tournament_name="Daily",
            tournament_league=self.league,
        )
        generate_upcoming_events()
        count1 = Event.objects.count()
        generate_upcoming_events()
        self.assertEqual(Event.objects.count(), count1)
