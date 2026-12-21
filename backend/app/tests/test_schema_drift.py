"""Schema drift detection tests.

These tests validate that Django serializer output matches the Pydantic
schemas used by celery workers. If a model/serializer field changes but
the Pydantic schema isn't updated, these tests fail immediately.

Run: just test::run 'python manage.py test app.tests.test_schema_drift -v 2'
"""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from pydantic import ValidationError

from discordbot.schemas import (
    DiscordEventStateSchema,
    MessageLogSchema,
    SyncDiscordStateSchema,
)
from events.models import Event
from events.schemas import (
    EventTaskSchema,
    RepeaterSubscriberSchema,
    ScheduledEventDueSchema,
)
from events.serializers import EventSerializer
from org.models import Organization


class EventTaskSchemaDriftTest(TestCase):
    """Verify EventSerializer output validates against EventTaskSchema schema."""

    def test_serializer_output_matches_schema(self) -> None:
        org = Organization.objects.create(
            name="Schema Test Org", discord_server_id="123456"
        )
        event = Event.objects.create(
            organization=org,
            name="Schema Test Event",
            state="signups_open",
            scheduled_at=timezone.now() + timedelta(days=1),
            discord_announcement=True,
            discord_announcement_channel_id="999",
        )

        # Simulate what get_event_for_task returns
        data = EventSerializer(event).data
        data["organization_discord_server_id"] = org.discord_server_id or ""
        data["event_repeater_id"] = event.event_repeater_id

        # This will raise ValidationError if schema drifts from serializer
        parsed = EventTaskSchema.model_validate(data)
        self.assertEqual(parsed.id, event.pk)
        self.assertEqual(parsed.name, "Schema Test Event")
        self.assertEqual(parsed.organization_discord_server_id, "123456")
        self.assertTrue(parsed.discord_announcement)

    def test_admission_settings_survive_json_round_trip(self) -> None:
        org = Organization.objects.create(name="Admission schema org")
        event = Event.objects.create(
            organization=org, name="Admission schema event", scheduled_at=timezone.now()
        )
        defaults = {
            "ineligible_signup_handling": "pending_approval",
            "refusal_fix_channel_id": "",
            "refusal_fix_label": "Ask an event host",
            "refusal_fix_host_fallback": True,
        }
        configured = {
            "ineligible_signup_handling": "refuse",
            "refusal_fix_channel_id": "123456789012345678",
            "refusal_fix_label": "Ask for help",
            "refusal_fix_host_fallback": False,
        }
        for expected in (defaults, configured):
            for field, value in expected.items():
                setattr(event, field, value)
            event.save()
            dumped = EventTaskSchema.model_validate(
                EventSerializer(event).data
            ).model_dump(mode="json")
            self.assertEqual({key: dumped.get(key) for key in expected}, expected)
        legacy = EventTaskSchema.model_validate(
            {
                "id": 1,
                "name": "Legacy",
                "state": "upcoming",
                "scheduled_at": timezone.now(),
            }
        ).model_dump(mode="json")
        self.assertEqual({key: legacy.get(key) for key in defaults}, defaults)

    def test_unknown_admission_policy_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            EventTaskSchema.model_validate(
                {
                    "id": 1,
                    "name": "Invalid",
                    "state": "upcoming",
                    "scheduled_at": timezone.now(),
                    "ineligible_signup_handling": "unknown",
                }
            )

    def test_missing_required_field_raises(self) -> None:
        """EventTaskSchema requires id and name at minimum."""
        with self.assertRaises(ValidationError):
            EventTaskSchema(state="upcoming", scheduled_at=timezone.now())

    def test_extra_fields_ignored(self):
        """Extra fields from serializer don't break the schema."""
        data = {
            "id": 1,
            "name": "Test",
            "state": "upcoming",
            "scheduled_at": timezone.now().isoformat(),
            "organization": 1,
            "some_new_field": "should be ignored",
        }
        parsed = EventTaskSchema.model_validate(data)
        self.assertEqual(parsed.id, 1)


class MessageLogSchemaDriftTest(TestCase):
    def test_log_entry_validates(self):
        data = {
            "id": 1,
            "channel_id": "123",
            "source": "signup_reminder",
            "source_id": 1,
            "discord_message_id": "456",
            "status_code": 200,
            "success": True,
            "response_data": {"id": "789"},
            "created_at": "2026-01-01T00:00:00Z",
        }
        parsed = MessageLogSchema.model_validate(data)
        self.assertEqual(parsed.source, "signup_reminder")
        self.assertTrue(parsed.success)


class SyncDiscordStateSchemaDriftTest(TestCase):
    def test_sync_state_validates(self) -> None:
        data = {
            "active_events": [{"pk": 1, "name": "Test", "state": "signups_open"}],
            "existing_logs": [["event_announcement", 1]],
            "events_with_signup": [1],
            "events_with_scheduled": [],
            "events_with_recent_attempt": [],
            "events_with_signup_blocked": [2],
        }
        parsed = SyncDiscordStateSchema.model_validate(data)
        self.assertEqual(len(parsed.active_events), 1)
        self.assertEqual(parsed.events_with_signup_blocked, [2])
        del data["events_with_signup_blocked"]
        self.assertEqual(
            SyncDiscordStateSchema.model_validate(data).events_with_signup_blocked, []
        )


class DiscordEventStateSchemaDriftTest(TestCase):
    def test_discord_state_validates(self):
        data = {
            "has_discord_event": True,
            "discord_event_pk": 5,
            "scheduled_event_id": "999",
            "signup_posted": True,
            "fired_actions": ["send_signup_post", "create_scheduled_event"],
            "has_dms": False,
        }
        parsed = DiscordEventStateSchema.model_validate(data)
        self.assertTrue(parsed.has_discord_event)
        self.assertEqual(len(parsed.fired_actions), 2)


class RepeaterSubscriberSchemaDriftTest(TestCase):
    def test_subscriber_validates(self):
        data = {"user_pk": 1, "discord_id": "123456", "org_user_pk": 10}
        parsed = RepeaterSubscriberSchema.model_validate(data)
        self.assertEqual(parsed.discord_id, "123456")


class ScheduledEventDueSchemaDriftTest(TestCase):
    def test_scheduled_event_validates(self):
        data = {
            "pk": 1,
            "is_recurring": True,
            "next_post_at": "2026-01-01T00:00:00Z",
            "template": {
                "name": "Weekly Inhouse",
                "template_type": "event",
                "title": "Weekly Inhouse Night",
                "description": "Join us for the weekly inhouse!",
                "color": "#7289DA",
                "channel_id": "123456",
                "include_rsvp": True,
            },
        }
        parsed = ScheduledEventDueSchema.model_validate(data)
        self.assertTrue(parsed.is_recurring)
        self.assertEqual(parsed.template.title, "Weekly Inhouse Night")
        self.assertEqual(parsed.template.color, "#7289DA")
