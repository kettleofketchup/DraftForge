"""Signup-time messages rendered on the backend: web receipts and reachability text."""

from datetime import timedelta
from typing import Any
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from app.models import CustomUser, GameType
from discordbot.dm.send import DMOutcome, DMRequest
from discordbot.models import DMKind, DMStatus
from events.constants import ActorRole, SignupMeans
from events.discord import handlers
from events.discord._shared import event_presentation
from events.models import Event, EventState, SignupStatus
from events.models.config import RollCallMode
from events.signups.ledger import SignupActor
from events.signups.lifecycle import create_tentative_signup, process_rsvp
from events.tests.actors import SYSTEM
from notifications.registry import MessageKey
from notifications.renderers.rsvp import (
    MANDATORY_READY_DM,
    MANDATORY_STAFF_CHECK,
    reachability_check,
    signup_message_key,
    signup_receipt,
)
from notifications.tasks import send_signup_receipt
from notifications.tests.fakes import plan_everyone
from org.models import Organization

SITE = "https://site.example"
ENQUEUE = "notifications.signup_receipts.send_signup_receipt.delay"


def _web(user: CustomUser) -> SignupActor:
    return SignupActor(user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB)


@override_settings(SITE_URL=SITE)
class SignupRendererTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Receipt Org")
        self.event = Event.objects.create(
            name="Friday Inhouse",
            organization=self.org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            auto_approve=True,
        )

    def _ready_check(self, mode: str, *, notify: bool = True) -> None:
        self.event.roll_call_enabled = True
        self.event.roll_call_mode = mode
        self.event.ready_check_notify_on_signup = notify

    def test_no_ready_check_no_note_and_plain_receipt_key(self) -> None:
        self.assertIsNone(reachability_check(self.event))
        self.assertEqual(
            signup_message_key(self.event, signed_up=True),
            MessageKey.RSVP_SIGNUP_RECEIPT,
        )

    @override_settings(READY_CHECK_AUTOMATIC_LIVE=True)
    def test_automatic_ready_check_is_the_reachability_check(self) -> None:
        self._ready_check(RollCallMode.AUTOMATIC)
        self.assertEqual(reachability_check(self.event), MANDATORY_READY_DM)
        self.assertIn("mandatory", MANDATORY_READY_DM)
        self.assertIn("Ready button", MANDATORY_READY_DM)
        self.assertEqual(
            signup_message_key(self.event, signed_up=True),
            MessageKey.RSVP_REACHABILITY_CHECK,
        )
        self.assertEqual(
            signup_message_key(self.event, signed_up=False),
            MessageKey.RSVP_SIGNUP_RECEIPT,
        )
        presentation = event_presentation(self.event)
        self.assertTrue(presentation.reachability_check)
        self.assertEqual(presentation.confirmation_note, MANDATORY_READY_DM)

    def test_staff_verified_roll_call_says_mandatory_without_a_dm_check(self) -> None:
        self._ready_check(RollCallMode.MANUAL)
        self.assertEqual(reachability_check(self.event), MANDATORY_STAFF_CHECK)
        self.assertEqual(
            signup_message_key(self.event, signed_up=True),
            MessageKey.RSVP_SIGNUP_RECEIPT,
        )

    @override_settings(READY_CHECK_AUTOMATIC_LIVE=True)
    def test_notify_on_signup_off_drops_the_note_only(self) -> None:
        self._ready_check(RollCallMode.AUTOMATIC, notify=False)
        self.assertIsNone(reachability_check(self.event))
        self.assertEqual(
            signup_message_key(self.event, signed_up=True),
            MessageKey.RSVP_REACHABILITY_CHECK,
        )

    @override_settings(READY_CHECK_AUTOMATIC_LIVE=True)
    def test_receipt_text(self) -> None:
        self._ready_check(RollCallMode.AUTOMATIC)
        text = signup_receipt(self.event, SignupStatus.APPROVED)
        self.assertIn("**Friday Inhouse**", text)
        self.assertIn(MANDATORY_READY_DM, text)
        self.assertTrue(text.endswith(f"{SITE}/events/{self.event.pk}"))
        maybe = signup_receipt(self.event, SignupStatus.TENTATIVE)
        self.assertIn("signed up as a Maybe", maybe)
        self.assertNotIn(MANDATORY_READY_DM, maybe)
        fill = signup_receipt(self.event, SignupStatus.WAITLISTED, maybe=True)
        self.assertIn(
            "signed up as a Maybe for **Friday Inhouse** and on the waitlist", fill
        )
        self.assertIn(MANDATORY_READY_DM, fill)


@override_settings(SITE_URL=SITE)
class WebSignupEnqueueTests(TestCase):
    def setUp(self) -> None:
        self.user = CustomUser.objects.create(username="web_member", discordId="555")
        self.org = Organization.objects.create(name="Web Org")
        self.event = Event.objects.create(
            name="Evt",
            organization=self.org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            auto_approve=True,
        )

    def _run(self, fn: Any, actor: SignupActor) -> mock.MagicMock:
        with (
            mock.patch(ENQUEUE) as delay,
            self.captureOnCommitCallbacks(execute=True),
        ):
            fn(self.event, self.user, actor=actor)
        return delay

    def test_web_signup_enqueues_one_receipt(self) -> None:
        delay = self._run(process_rsvp, _web(self.user))
        delay.assert_called_once()
        kwargs = delay.call_args.kwargs
        self.assertEqual(
            (
                kwargs["message_key"],
                kwargs["user_id"],
                kwargs["event_id"],
                kwargs["result"],
            ),
            ("rsvp.signup_receipt", self.user.pk, self.event.pk, "signed_up"),
        )
        self.assertIn("Evt", kwargs["content"])

    def test_web_tentative_enqueues_tentative_receipt(self) -> None:
        delay = self._run(create_tentative_signup, _web(self.user))
        self.assertEqual(delay.call_args.kwargs["result"], "tentative")

    def test_discord_and_system_signups_enqueue_nothing(self) -> None:
        for n, means in enumerate(
            (SignupMeans.DISCORD_BUTTON, SignupMeans.DISCORD_REACTION, None)
        ):
            with self.subTest(means=means):
                self.user = CustomUser.objects.create(username=f"other_{n}")
                actor = (
                    SYSTEM
                    if means is None
                    else SignupActor.discord(self.user, means=means)
                )
                delay = self._run(process_rsvp, actor)
                delay.assert_not_called()

    def test_enqueue_waits_for_commit(self) -> None:
        with mock.patch(ENQUEUE) as delay, self.captureOnCommitCallbacks() as hooks:
            process_rsvp(self.event, self.user, actor=_web(self.user))
        self.assertTrue(hooks)
        delay.assert_not_called()


class SendSignupReceiptTaskTests(TestCase):
    def test_task_sends_through_the_choke_point(self) -> None:
        sent: list[DMRequest] = []

        def fake_send(request: DMRequest, **_: Any) -> DMOutcome:
            sent.append(request)
            return DMOutcome(
                status=DMStatus.SENT,
                ledger_id=3,
                message_id="m",
                channel_id="c",
                error_code=None,
            )

        attempt = "0b6f0b52-2a43-4b8e-9d71-8a1f2a9f9c11"
        with (
            plan_everyone({7: "555"}) as record,
            mock.patch("notifications.dispatch.send_dm", side_effect=fake_send),
        ):
            summary = send_signup_receipt(
                "rsvp.reachability_check", 7, 31, attempt, "signed_up", "hi"
            )
        self.assertEqual(summary, "sent 1")
        [request] = sent
        self.assertEqual(request.kind, DMKind.SIGNUP_CONFIRMATION)
        self.assertEqual(request.idempotency_key, f"signup_confirmation:web:{attempt}")
        self.assertEqual(
            dict(request.context),
            {"result": "signed_up", "source": "web", "attempt_id": attempt},
        )
        self.assertEqual(request.content, "hi")
        record.assert_called_once()


class HandlerPresentationTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Handler Org")
        self.event = Event.objects.create(
            name="Evt",
            organization=self.org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            auto_approve=True,
        )

    def test_decline_and_tentative_replies_carry_the_event(self) -> None:
        declined = handlers.handle_decline_button(self.event.pk, "880000000000000001")
        self.assertEqual(declined["action"], "declined")
        self.assertEqual(declined["event"]["event_id"], self.event.pk)
        self.assertIn("reachability_check", declined["event"])
