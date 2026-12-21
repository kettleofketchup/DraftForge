"""Admission settings are shared CRUD configuration, not inherited org policy."""

from datetime import time, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.utils import timezone
from rest_framework.test import APIClient

from events.models import EventRepeater, OrgEventDefaults
from events.repeater import (
    DISCORD_CONFIG_FIELDS,
    EVENT_CONFIG_FIELDS,
    create_off_schedule_event,
    generate_events_for_repeater,
)
from events.serializers import (
    EventRepeaterSerializer,
    EventSerializer,
    OrgEventDefaultsSerializer,
)
from events.tests.base import EventTestCase

DEFAULTS: dict[str, Any] = {
    "ineligible_signup_handling": "pending_approval",
    "refusal_fix_channel_id": "",
    "refusal_fix_label": "Ask an event host",
    "refusal_fix_host_fallback": True,
    "membership_requirement": "none",
    "membership_discord_role_ids": [],
}
CONFIGURED: dict[str, Any] = {
    "ineligible_signup_handling": "refuse",
    "refusal_fix_channel_id": "123456789012345678",
    "refusal_fix_label": "Ask for help",
    "refusal_fix_host_fallback": False,
    "membership_requirement": "discord_role",
    "membership_discord_role_ids": ["111111111111111111"],
}


class SignupAdmissionSettingsTests(EventTestCase):
    def setUp(self) -> None:
        # Discord membership modes need the organization's server.
        self.org.discord_server_id = "876543210987654321"
        self.org.save()
        self.repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Admission series",
            frequency="weekly",
            day_of_week=1,
            time_of_day=time(20),
            starts_at=timezone.localdate(),
            is_active=False,
        )
        self.defaults, _ = OrgEventDefaults.objects.get_or_create(organization=self.org)
        self.cases = (
            (self.event, EventSerializer, "events"),
            (self.repeater, EventRepeaterSerializer, "repeaters"),
            (self.defaults, OrgEventDefaultsSerializer, "defaults"),
        )

    def test_refusal_routing_is_discord_configuration(self) -> None:
        for field in (
            "refusal_fix_channel_id",
            "refusal_fix_label",
            "refusal_fix_host_fallback",
        ):
            with self.subTest(field=field):
                self.assertIn(field, DISCORD_CONFIG_FIELDS)
                self.assertNotIn(field, EVENT_CONFIG_FIELDS)
        self.assertIn("ineligible_signup_handling", EVENT_CONFIG_FIELDS)

    def test_exact_defaults_and_round_trip(self) -> None:
        for obj, serializer_cls, _ in self.cases:
            with self.subTest(model=type(obj).__name__):
                data = serializer_cls(obj).data
                self.assertEqual({key: data.get(key) for key in DEFAULTS}, DEFAULTS)
                serializer = serializer_cls(obj, data=CONFIGURED, partial=True)
                self.assertTrue(serializer.is_valid(), serializer.errors)
                serializer.save()
                obj.refresh_from_db()
                self.assertEqual(
                    {key: getattr(obj, key) for key in CONFIGURED}, CONFIGURED
                )

    def test_validation_and_label_trimming(self) -> None:
        invalid = (
            ("ineligible_signup_handling", "unknown"),
            ("refusal_fix_channel_id", "not-a-snowflake"),
            ("refusal_fix_channel_id", "1" * 21),
            ("refusal_fix_label", ""),
            ("refusal_fix_label", "   "),
            ("refusal_fix_label", "a" * 101),
        )
        for obj, serializer_cls, _ in self.cases:
            for field, value in invalid:
                with self.subTest(model=type(obj).__name__, field=field, value=value):
                    serializer = serializer_cls(obj, data={field: value}, partial=True)
                    self.assertFalse(serializer.is_valid())
                    self.assertIn(field, serializer.errors)
            serializer = serializer_cls(
                obj, data={"refusal_fix_label": "  Ask for help  "}, partial=True
            )
            self.assertTrue(serializer.is_valid(), serializer.errors)
            serializer.save()
            obj.refresh_from_db()
            self.assertEqual(obj.refusal_fix_label, "Ask for help")

    def test_authorized_editor_and_outsider(self) -> None:
        client = APIClient()
        for obj, _, resource in self.cases:
            url = f"/api/events/{resource}/{obj.pk}/"
            if resource == "events":
                url = f"/api/events/{obj.pk}/"
            with self.subTest(resource=resource):
                client.force_authenticate(self.unrelated_user)
                denied = client.patch(url, CONFIGURED, format="json")
                self.assertIn(denied.status_code, (403, 404), denied.content)
                client.force_authenticate(self.admin)
                response = client.patch(url, CONFIGURED, format="json")
                self.assertEqual(response.status_code, 200, response.content)
                obj.refresh_from_db()
                self.assertEqual(
                    {key: getattr(obj, key) for key in CONFIGURED}, CONFIGURED
                )

    @patch("events.repeater.notify_new_event")
    @patch("events.repeater.notify_create_discord_event")
    def test_generation_and_oneoff_copy_with_override(
        self, _create: MagicMock, _notify: MagicMock
    ) -> None:
        self.repeater.is_active = True
        for field, value in CONFIGURED.items():
            setattr(self.repeater, field, value)
        self.repeater.save()
        generated = generate_events_for_repeater(self.repeater)
        self.assertTrue(generated)
        for event in generated:
            self.assertEqual(
                {key: getattr(event, key) for key in CONFIGURED}, CONFIGURED
            )
        oneoff = create_off_schedule_event(
            self.repeater,
            scheduled_at=timezone.now() + timedelta(days=40),
            created_by=self.admin,
            overrides={"refusal_fix_label": "One-off help"},
        )
        self.assertEqual(
            {key: getattr(oneoff, key) for key in CONFIGURED},
            {**CONFIGURED, "refusal_fix_label": "One-off help"},
        )

    def test_org_defaults_remain_prefill_only(self) -> None:
        serializer = OrgEventDefaultsSerializer(
            self.defaults, data=CONFIGURED, partial=True
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        event = self.make_event()
        self.assertEqual({key: getattr(event, key) for key in DEFAULTS}, DEFAULTS)
