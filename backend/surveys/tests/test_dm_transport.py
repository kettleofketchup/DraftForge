import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests
from django.test import override_settings
from rest_framework.test import APIClient

from discordbot.dm import send as dm
from discordbot.models import DiscordDM, DMStatus
from surveys import internal_client
from surveys.delivery.dm import plan_survey_dms
from surveys.internal_schemas import SurveyDMPlan
from surveys.models import SurveyInvitation
from surveys.services.lifecycle import close_survey, pause_event, reconcile_event
from surveys.tasks import dispatch_due_surveys
from surveys.tests.test_submissions import RespondentFixture


@override_settings(
    TEST=False,
    DISCORD_BOT_TOKEN="offline-test-token",
    INTERNAL_SERVICE_TOKEN="survey-internal-test",
)
class SurveyDMTransportTests(RespondentFixture):
    def setUp(self) -> None:
        super().setUp()
        self.actor.discordId = "123456789"
        self.actor.save()
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN="survey-internal-test")
        self.next_message_id: int = 901

    def internal_post(self, path: str, body: dict[str, object]) -> requests.Response:
        response = self.api.post(f"/api/internal{path}", body, format="json")
        result = requests.Response()
        result.status_code = response.status_code
        result._content = response.content
        return result

    def discord_post(
        self, method: str, url: str, **kwargs: object
    ) -> requests.Response:
        result = requests.Response()
        result.status_code = 200
        message_id = "900"
        if not url.endswith("/users/@me/channels"):
            message_id = str(self.next_message_id)
            self.next_message_id += 1
        result._content = json.dumps({"id": message_id}).encode()
        return result

    @contextmanager
    def bridge(self) -> Iterator[MagicMock]:
        with (
            patch(
                "common.internal_client.transport.post", side_effect=self.internal_post
            ),
            patch("django.utils.timezone.now", side_effect=lambda: self.now),
            patch(
                "discordbot.dm.send._rate_limited_request",
                side_effect=self.discord_post,
            ) as transport,
        ):
            yield transport

    def assert_pending_form(self) -> None:
        client = APIClient()
        client.force_authenticate(self.actor)
        response = client.get("/api/surveys/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def message_count(self, transport: MagicMock) -> int:
        return sum(
            call.args[1].endswith("/messages") for call in transport.call_args_list
        )

    def send(
        self,
        plan: SurveyDMPlan,
        *,
        on_claimed: Callable[[int, DMStatus], None] | None = None,
    ) -> dm.DMOutcome:
        return dm.send_dm(
            dm.DMRequest(
                kind=dm.DMKind.POST_EVENT_SURVEY,
                idempotency_key=plan.idempotency_key,
                discord_user_id=plan.discord_user_id,
                recipient_user_id=plan.recipient_user_id,
                organization_id=plan.organization_id,
                survey_claim=plan.survey_claim,
                context={
                    "survey_id": str(plan.survey_id),
                    "purpose": plan.survey_claim.purpose,
                },
                content=plan.content,
            ),
            on_claimed=on_claimed,
        )

    def test_worker_sends_once_and_one_reminder_with_real_ledger(self) -> None:
        with self.bridge() as transport:
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "delivered": 1})
            self.assertEqual(dispatch_due_surveys(), {"planned": 0})
            self.assertEqual(self.message_count(transport), 1)
            self.now += timedelta(days=3)
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "delivered": 1})
            self.assertEqual(dispatch_due_surveys(), {"planned": 0})
            self.assertEqual(self.message_count(transport), 2)
        self.assertEqual(DiscordDM.objects.count(), 2)
        self.assertEqual(
            set(DiscordDM.objects.values_list("survey_purpose", flat=True)),
            {"invitation", "reminder"},
        )

    def test_lost_finalize_reconciles_without_another_transport(self) -> None:
        (plan,) = plan_survey_dms(now=self.now, limit=100)
        with self.bridge() as transport:
            self.assertEqual(self.send(plan).status, DMStatus.SENT)
            self.now += timedelta(minutes=3)
            self.assertEqual(dispatch_due_surveys(), {"planned": 0})
            self.assertEqual(self.message_count(transport), 1)
        self.assertEqual(SurveyInvitation.objects.get().invitation_state, "delivered")
        self.assertEqual(DiscordDM.objects.get().attempts, 1)

    def test_claim_crash_pending_duplicate_and_strict_stale_recovery(self) -> None:
        (plan,) = plan_survey_dms(now=self.now, limit=100)
        with self.bridge() as transport:
            claim = dm.claim_dm(
                dm._claim_body(plan_to_request(plan), "crashed-central", None)
            )
            self.assertTrue(claim.granted)
            self.assertEqual(self.send(plan).status, "duplicate")
            self.assertEqual(internal_client.finalize_dm(plan.survey_claim), "pending")
            self.now += timedelta(seconds=600)
            self.assertEqual(dispatch_due_surveys(), {"planned": 0})
            self.assertEqual(self.message_count(transport), 0)
            self.now += timedelta(microseconds=1)
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "delivered": 1})
            self.assertEqual(dispatch_due_surveys(), {"planned": 0})
            self.assertEqual(self.message_count(transport), 1)
        self.assertEqual(DiscordDM.objects.get().pk, claim.id)
        self.assertEqual(DiscordDM.objects.get().attempts, 2)

    def test_stale_a_transport_is_suppressed_after_b_replaces_open_lease(self) -> None:
        (a,) = plan_survey_dms(now=self.now, limit=100)
        replacement: list[SurveyDMPlan] = []

        def replace_lease(ledger_id: int, status: DMStatus) -> None:
            pause_event(event_id=self.event.pk, now=self.now)
            reconcile_event(event_id=self.event.pk, now=self.now)
            self.now += timedelta(seconds=601)
            replacement.extend(plan_survey_dms(now=self.now, limit=100))
            self.assertEqual(
                self.survey.__class__.objects.get(pk=self.survey.pk).state, "open"
            )

        with self.bridge() as transport:
            self.assertTrue(internal_client.authorize_dm(a.survey_claim))
            self.assertEqual(
                self.send(a, on_claimed=replace_lease).status, DMStatus.FAILED
            )
            (b,) = replacement
            self.assertNotEqual(a.survey_claim.fence, b.survey_claim.fence)
            self.assertEqual(self.message_count(transport), 0)
            self.assertEqual(internal_client.finalize_dm(a.survey_claim), "stale")
            self.assertEqual(
                SurveyInvitation.objects.get().invitation_lease_token,
                b.survey_claim.fence,
            )
            self.assertEqual(self.send(b).status, DMStatus.SENT)
            self.assertEqual(internal_client.finalize_dm(b.survey_claim), "delivered")
            self.assertEqual(self.message_count(transport), 1)
        self.assertEqual(DiscordDM.objects.count(), 1)

    def test_pause_close_submit_and_eligibility_loss_stop_planned_transport(
        self,
    ) -> None:
        for operation in ("pause", "close", "submit", "eligibility", "prerequisites"):
            with self.subTest(operation=operation):
                self.survey.state = "open"
                self.survey.save()
                self.event.host = self.actor
                self.event.state = "completed"
                self.event.save()
                SurveyInvitation.objects.filter(pk=self.invitation.pk).update(
                    submitted=False,
                    invitation_state="pending",
                    invitation_lease_token=None,
                    invitation_lease_until=None,
                )
                (plan,) = plan_survey_dms(now=self.now, limit=100)
                if operation == "pause":
                    pause_event(event_id=self.event.pk, now=self.now)
                elif operation == "close":
                    close_survey(
                        survey_id=self.survey.pk, actor=self.admin, now=self.now
                    )
                elif operation == "submit":
                    self.submit()
                elif operation == "eligibility":
                    self.event.host = None
                    self.event.save()
                else:
                    self.event.state = "in_progress"
                    self.event.save()
                with self.bridge() as transport:
                    self.assertFalse(internal_client.authorize_dm(plan.survey_claim))
                    self.send(plan)
                    self.assertEqual(self.message_count(transport), 0)

    @override_settings(TEST=True, TEST_DISCORD_USER_ID="", DISCORD_BOT_TOKEN="")
    def test_test_mode_skip_is_not_delivery_and_pending_form_survives(self) -> None:
        with self.bridge() as transport:
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "skipped": 1})
            transport.assert_not_called()
        self.assertEqual(DiscordDM.objects.get().status, DMStatus.SKIPPED_TEST_MODE)
        self.assert_pending_form()

    def test_missing_discord_is_skipped_and_form_survives(self) -> None:
        self.actor.discordId = None
        self.actor.save()
        with self.bridge() as transport:
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "skipped": 1})
            transport.assert_not_called()
        self.assertEqual(DiscordDM.objects.get().status, DMStatus.SKIPPED_NO_DISCORD)
        self.assert_pending_form()

    def test_blocked_recipient_is_terminal_with_form_fallback(self) -> None:
        def blocked(method: str, url: str, **kwargs: object) -> requests.Response:
            response = self.discord_post(method, url, **kwargs)
            if url.endswith("/messages"):
                response.status_code = 403
                response._content = (
                    b'{"code":50007,"message":"Cannot send messages to this user"}'
                )
            return response

        with self.bridge() as transport:
            transport.side_effect = blocked
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "failed": 1})
            self.now += timedelta(minutes=3)
            self.assertEqual(dispatch_due_surveys(), {"planned": 0})
            self.assertEqual(self.message_count(transport), 1)
        self.assert_pending_form()

    def test_unavailable_central_ledger_never_calls_discord_or_completes_intent(
        self,
    ) -> None:
        original = self.internal_post

        def unavailable(path: str, body: dict[str, object]) -> requests.Response:
            if path == "/discord/dms/claim/":
                response = requests.Response()
                response.status_code = 503
                return response
            return original(path, body)

        with (
            self.bridge() as transport,
            patch("common.internal_client.transport.post", side_effect=unavailable),
            patch("discordbot.internal_client.dm_ledger._RETRY_DELAYS", ()),
        ):
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "retry": 1})
            transport.assert_not_called()
        self.assertEqual(SurveyInvitation.objects.get().invitation_state, "retry")
        self.assertFalse(DiscordDM.objects.exists())


def plan_to_request(plan: SurveyDMPlan) -> dm.DMRequest:
    return dm.DMRequest(
        kind=dm.DMKind.POST_EVENT_SURVEY,
        idempotency_key=plan.idempotency_key,
        discord_user_id=plan.discord_user_id,
        recipient_user_id=plan.recipient_user_id,
        organization_id=plan.organization_id,
        survey_claim=plan.survey_claim,
        context={
            "survey_id": str(plan.survey_id),
            "purpose": plan.survey_claim.purpose,
        },
        content=plan.content,
    )
