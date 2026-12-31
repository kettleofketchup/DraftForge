"""send_profile_reminder DMs each signup the profile gaps they can fix."""

from typing import Any
from unittest.mock import patch

import requests
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from app.models import CustomUser
from common.internal_api.auth import InternalServiceUser
from common.internal_client import transport
from discordbot.dm.keys import profile_reminder_key
from discordbot.models import (
    DiscordDM,
    DiscordMessageLog,
    DMKind,
    DMStatus,
    DMSubject,
)
from discordbot.tests.ledger_bridge import ledger_bridge
from events.constants import SignupStatus
from events.eligibility_contract.reasons import ReasonCode
from events.internal_client import get_event_signups as real_get_event_signups
from events.models import EventSignup
from events.profile_reminder import edit_profile_url
from events.signups.views import EventSignupViewSet
from events.tasks import fire_event_reminder, send_profile_reminder
from events.tests.test_discord_tasks import (
    FakeDiscord,
    _configured_response,
    _DiscordTaskTestCase,
)
from user.models import PositionsModel

ANNOUNCEMENT_CHANNEL = "100000000000000003"


class RecordingDiscord(FakeDiscord):
    def __init__(self) -> None:
        super().__init__()
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        if not url.endswith("/users/@me/channels"):
            self.bodies.append(kwargs["json"])
        return super().__call__(method, url, **kwargs)


def _signup_list_via_view(path: str, params: dict | None = None) -> requests.Response:
    request = APIRequestFactory().get(f"/api{path}", params)
    force_authenticate(request, user=InternalServiceUser())
    drf_response = EventSignupViewSet.as_view({"get": "list"})(request)
    drf_response.render()
    response = requests.Response()
    response.status_code = drf_response.status_code
    response._content = drf_response.content
    return response


def _internal_signups(event_id: int) -> list[Any]:
    with patch.object(transport, "api_get", _signup_list_via_view):
        return real_get_event_signups(event_id)


@override_settings(TEST=False)
class ProfileReminderDMTest(_DiscordTaskTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(ledger_bridge())
        self.discord = RecordingDiscord()
        self.enterContext(
            patch("discordbot.dm.send._rate_limited_request", side_effect=self.discord)
        )
        self.channel_http = self.enterContext(
            patch(
                "discordbot.utils._rate_limited_request",
                side_effect=_configured_response,
            )
        )
        self.enterContext(
            patch("events.tasks.get_event_signups", side_effect=_internal_signups)
        )
        self.event.discord_profile_reminder = True
        self.event.discord_announcement_channel_id = ANNOUNCEMENT_CHANNEL
        self.event.save()

    def _signup(
        self,
        username: str,
        *,
        steam: int | None,
        discord_id: str = "",
        status: str = SignupStatus.RSVP,
        unmet: list[str] | None = None,
    ) -> CustomUser:
        user = CustomUser.objects.create_user(username=username, password="pw")
        user.positions = PositionsModel.objects.create()
        user.steam_account_id = steam
        user.discordId = discord_id
        user.save()
        EventSignup.objects.create(
            event=self.event, user=user, status=status, unmet_requirements=unmet or []
        )
        return user

    def _row(self, user: CustomUser) -> DiscordDM:
        return DiscordDM.objects.get(
            idempotency_key=profile_reminder_key(
                event_id=self.event.pk, user_pk=user.pk
            )
        )

    def _dm_text(self, user: CustomUser) -> str:
        row = self._row(user)
        (body,) = [b for b in self.discord.bodies if b.get("nonce") == f"dm{row.pk}"]
        embed = body["embeds"][0]
        return f"{embed['title']}\n{embed['description']}"

    def test_only_signups_with_fixable_gaps_get_a_dm(self) -> None:
        complete = self._signup("pr_complete", steam=1001, discord_id="710000001")
        no_steam = self._signup("pr_no_steam", steam=None, discord_id="710000002")
        rank = self._signup(
            "pr_rank",
            steam=1003,
            discord_id="710000003",
            unmet=[ReasonCode.DOTA_RANK_UNDECLARED, ReasonCode.MMR_UNVERIFIED],
        )
        unfixable = self._signup(
            "pr_unfixable",
            steam=1004,
            discord_id="710000004",
            unmet=[ReasonCode.MMR_UNVERIFIED, ReasonCode.BELOW_MIN_MMR],
        )
        cancelled = self._signup(
            "pr_cancelled",
            steam=None,
            discord_id="710000005",
            status=SignupStatus.CANCELLED,
        )
        no_discord = self._signup("pr_no_discord", steam=None)

        send_profile_reminder(self.event.pk)

        recipients = set(
            DiscordDM.objects.filter(kind=DMKind.PROFILE_REMINDER).values_list(
                "recipient_id", flat=True
            )
        )
        self.assertEqual(recipients, {no_steam.pk, rank.pk})
        for user in (complete, unfixable, cancelled, no_discord):
            self.assertNotIn(user.pk, recipients)
        self.assertEqual(self.discord.posts, 2)

    def test_dm_lists_gaps_event_and_edit_profile_link(self) -> None:
        user = self._signup(
            "pr_gaps",
            steam=None,
            discord_id="710000010",
            unmet=[ReasonCode.RANK_SCREENSHOT_MISSING, ReasonCode.MMR_UNVERIFIED],
        )

        send_profile_reminder(self.event.pk)

        text = self._dm_text(user)
        self.assertIn(self.event.name, text)
        self.assertIn("Steam friend ID missing", text)
        self.assertIn("Rank screenshot missing", text)
        self.assertNotIn("MMR not verified", text)
        self.assertIn(edit_profile_url(), text)
        self.assertTrue(edit_profile_url().endswith("/edit-profile"))
        row = self._row(user)
        self.assertEqual(row.status, DMStatus.SENT)
        self.assertEqual(row.subject_type, DMSubject.EVENT)
        self.assertEqual(row.subject_id, self.event.pk)
        self.assertEqual(row.organization_id, self.org.pk)
        self.assertEqual(
            row.context,
            {"gaps": [ReasonCode.STEAM_ID_MISSING, ReasonCode.RANK_SCREENSHOT_MISSING]},
        )

    def test_stale_codes_on_approved_signup_ignored(self) -> None:
        self._signup(
            "pr_approved",
            steam=1020,
            discord_id="710000020",
            status=SignupStatus.APPROVED,
            unmet=[ReasonCode.DOTA_RANK_UNDECLARED],
        )

        send_profile_reminder(self.event.pk)

        self.assertFalse(DiscordDM.objects.filter(kind=DMKind.PROFILE_REMINDER))

    def test_channel_post_still_sent(self) -> None:
        self._signup("pr_channel", steam=None, discord_id="710000030")

        send_profile_reminder(self.event.pk)

        log = DiscordMessageLog.objects.get(
            source="profile_reminder", source_id=self.event.pk, success=True
        )
        self.assertEqual(log.channel_id, ANNOUNCEMENT_CHANNEL)
        lease = DiscordMessageLog.objects.get(
            source="profile_reminder_dm", source_id=self.event.pk
        )
        self.assertTrue(lease.success)
        self.assertEqual(lease.channel_id, "dm")

    def test_rerun_sends_no_duplicate_dms(self) -> None:
        user = self._signup("pr_rerun", steam=None, discord_id="710000040")

        send_profile_reminder(self.event.pk)
        send_profile_reminder(self.event.pk)
        self.assertEqual(self.discord.posts, 1)

        DiscordMessageLog.objects.filter(source="profile_reminder_dm").update(
            success=False
        )
        send_profile_reminder(self.event.pk)

        self.assertEqual(self.discord.posts, 1)
        self.assertEqual(self._row(user).status, DMStatus.SENT)

    def test_no_gaps_claims_no_lease(self) -> None:
        self._signup("pr_fine", steam=1050, discord_id="710000050")

        send_profile_reminder(self.event.pk)

        self.assertFalse(
            DiscordMessageLog.objects.filter(source="profile_reminder_dm").exists()
        )
        self.assertEqual(self.discord.posts, 0)

    def test_manual_fire_sends_dms(self) -> None:
        user = self._signup("pr_fire", steam=None, discord_id="710000060")

        result = fire_event_reminder(self.event.pk, "profile_reminder", self.admin.pk)

        self.assertTrue(result.startswith("Fired profile_reminder"), result)
        self.assertEqual(self._row(user).status, DMStatus.SENT)
        lease = DiscordMessageLog.objects.get(
            source="profile_reminder_dm", source_id=self.event.pk
        )
        self.assertEqual(lease.fired_by_id, self.admin.pk)

    def test_toggle_off_sends_nothing(self) -> None:
        self._signup("pr_off", steam=None, discord_id="710000070")
        self.event.discord_profile_reminder = False
        self.event.save()

        send_profile_reminder(self.event.pk)

        self.assertEqual(self.discord.posts, 0)
        self.channel_http.assert_not_called()


class SignupListEligibilityVisibilityTest(_DiscordTaskTestCase):
    def test_internal_service_sees_unmet_requirements(self) -> None:
        EventSignup.objects.create(
            event=self.event,
            user=self.user,
            status=SignupStatus.RSVP,
            unmet_requirements=[ReasonCode.DOTA_RANK_UNDECLARED],
        )

        (signup,) = _internal_signups(self.event.pk)

        self.assertEqual(signup.unmet_requirements, ["dota_rank_undeclared"])
