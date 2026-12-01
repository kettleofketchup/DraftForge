from django.contrib import admin
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from rest_framework.test import APIClient

from discordbot.admin import DiscordDMAdmin
from discordbot.models import (
    DiscordDM,
    DiscordEvent,
    DiscordEventDM,
    DMKind,
    DMStatus,
    DMType,
)
from discordbot.serializers_discord_event import DiscordEventDetailSerializer
from org.models import OrgUser
from surveys.tests.test_submissions import RespondentFixture


class SurveyDMPrivacyTests(RespondentFixture):
    def setUp(self) -> None:
        super().setUp()
        self.private = DiscordDM.objects.create(
            kind="post_event_survey",
            idempotency_key="private",
            organization=self.org,
            recipient=self.actor,
            context={"survey_id": str(self.survey.pk), "purpose": "invitation"},
            status=DMStatus.SENT,
        )
        self.public = DiscordDM.objects.create(
            kind=DMKind.SIGNUP_REMINDER, idempotency_key="public", organization=self.org
        )

    def test_model_permission_and_org_role_do_not_grant_private_ledger_access(
        self,
    ) -> None:
        self.admin.is_staff = True
        self.admin.save()
        self.admin.user_permissions.add(
            Permission.objects.get(codename="view_discorddm")
        )
        request = RequestFactory().get("/admin/discordbot/discorddm/")
        request.user = self.admin
        model_admin = DiscordDMAdmin(DiscordDM, admin.site)
        self.assertEqual(list(model_admin.get_queryset(request)), [self.public])
        self.assertFalse(model_admin.has_view_permission(request, self.private))
        self.assertTrue(model_admin.has_view_permission(request, self.public))

    def test_platform_operator_access_is_explicit(self) -> None:
        self.admin.is_superuser = True
        self.admin.save()
        request = RequestFactory().get("/")
        request.user = self.admin
        model_admin = DiscordDMAdmin(DiscordDM, admin.site)
        self.assertIn(self.private, model_admin.get_queryset(request))
        self.assertTrue(model_admin.has_view_permission(request, self.private))
        self.assertTrue(
            {"survey_invitation_id", "survey_purpose", "survey_fence"}.issubset(
                set(model_admin.get_exclude(request))
            )
        )

    def test_event_history_does_not_join_survey_ledger(self) -> None:
        discord_event = DiscordEvent.objects.create(event=self.event, guild_id="123")
        data = DiscordEventDetailSerializer(discord_event).data
        self.assertEqual(data["dms"], [])
        self.assertEqual(data["logs"], [])
        self.assertNotIn(str(self.survey.pk), str(data))
        self.assertNotIn(self.actor.username, str(data))

    def test_admin_http_search_detail_and_history_hide_both_purposes(self) -> None:
        DiscordDM.objects.create(
            kind=DMKind.POST_EVENT_SURVEY,
            idempotency_key="private-reminder",
            organization=self.org,
            recipient=self.actor,
            context={"survey_id": str(self.survey.pk), "purpose": "reminder"},
            status=DMStatus.FAILED,
        )
        self.admin.is_staff = True
        self.admin.save()
        self.admin.user_permissions.add(
            Permission.objects.get(codename="view_discorddm")
        )
        self.client.force_login(self.admin)
        response = self.client.get("/admin/discordbot/discorddm/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["cl"].queryset), [self.public])
        response = self.client.get(
            "/admin/discordbot/discorddm/", {"q": self.actor.username}
        )
        self.assertEqual(response.context["cl"].result_count, 0)
        for suffix in ("change/", "history/"):
            response = self.client.get(
                f"/admin/discordbot/discorddm/{self.private.pk}/{suffix}"
            )
            self.assertNotEqual(response.status_code, 200)
            self.assertNotContains(
                response, str(self.survey.pk), status_code=response.status_code
            )

    def test_org_owner_and_staff_event_history_keeps_ordinary_dms_only(self) -> None:
        discord_event = DiscordEvent.objects.create(event=self.event, guild_id="123")
        org_user = OrgUser.objects.create(organization=self.org, user=self.admin)
        ordinary = DiscordEventDM.objects.create(
            discord_event=discord_event,
            org_user=org_user,
            dm_type=DMType.SIGNUP_REMINDER,
            ledger_entry=self.public,
        )
        self.org.staff.add(self.actor)
        for user in (self.admin, self.actor):
            with self.subTest(user=user.pk):
                client = APIClient()
                client.force_authenticate(user)
                response = client.get(f"/api/events/{self.event.pk}/discord/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    [row["id"] for row in response.data["dms"]], [ordinary.pk]
                )
                self.assertNotIn(str(self.survey.pk), str(response.data))
                self.assertNotIn("post_event_survey", str(response.data))
                self.assertEqual(response.data["logs"], [])
