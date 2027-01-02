from django.core.exceptions import FieldDoesNotExist
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from app.models import CustomUser
from discordbot.admin import DiscordEventDMAdmin
from discordbot.models import (
    DiscordDM,
    DiscordEvent,
    DiscordEventDM,
    DMKind,
    DMStatus,
    DMType,
)
from discordbot.serializers_discord_event import DiscordEventDMSerializer
from events.models import Event
from org.models import Organization, OrgUser

REMOVED_FIELDS = ("responded", "response_text", "responded_at")


class DiscordEventDMFieldsTest(TestCase):
    def setUp(self) -> None:
        self.admin_user = CustomUser.objects.create_superuser(
            username="dm_admin", password="pw"
        )
        org = Organization.objects.create(name="DM Org", owner=self.admin_user)
        org_user = OrgUser.objects.create(user=self.admin_user, organization=org)
        event = Event.objects.create(
            organization=org,
            name="DM Event",
            scheduled_at=timezone.now(),
            created_by=self.admin_user,
        )
        de = DiscordEvent.objects.create(event=event, guild_id="111")
        self.dm = DiscordEventDM.objects.create(
            discord_event=de, org_user=org_user, dm_type=DMType.SIGNUP_REMINDER
        )

    def test_dm_type_only_offers_signup_reminder(self) -> None:
        self.assertEqual(DMType.choices, [(1, "Signup Reminder")])

    def test_response_fields_removed(self) -> None:
        for name in REMOVED_FIELDS:
            with self.subTest(name=name), self.assertRaises(FieldDoesNotExist):
                DiscordEventDM._meta.get_field(name)

    def test_serializer_omits_response_fields(self) -> None:
        data = DiscordEventDMSerializer(self.dm).data
        self.assertEqual(data["dm_type_display"], "Signup Reminder")
        for name in REMOVED_FIELDS:
            self.assertNotIn(name, data)

    def test_serializer_reports_the_ledger_outcome(self) -> None:
        self.dm.ledger_entry = DiscordDM.objects.create(
            kind=DMKind.SIGNUP_REMINDER,
            idempotency_key="refused",
            status=DMStatus.FAILED,
            error_code=50278,
        )
        data = DiscordEventDMSerializer(self.dm).data
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["error_code"], 50278)

    def test_serializer_without_a_ledger_row_has_no_outcome(self) -> None:
        data = DiscordEventDMSerializer(self.dm).data
        self.assertIsNone(data["status"])
        self.assertIsNone(data["error_code"])

    def test_admin_does_not_reference_response_fields(self) -> None:
        for name in REMOVED_FIELDS:
            self.assertNotIn(name, DiscordEventDMAdmin.list_display)
            self.assertNotIn(name, DiscordEventDMAdmin.list_filter)

    def test_admin_changelist_and_change_page_render(self) -> None:
        self.client.force_login(self.admin_user)
        changelist = reverse("admin:discordbot_discordeventdm_changelist")
        self.assertEqual(self.client.get(changelist).status_code, 200)
        filtered = self.client.get(changelist, {"dm_type__exact": "1"})
        self.assertEqual(filtered.status_code, 200)
        self.assertContains(filtered, "Signup Reminder")
        change = reverse("admin:discordbot_discordeventdm_change", args=[self.dm.pk])
        self.assertEqual(self.client.get(change).status_code, 200)
