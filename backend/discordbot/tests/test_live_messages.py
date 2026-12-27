"""Persistence and fencing for refreshes of delivered Discord messages."""

from datetime import UTC, datetime, timedelta
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from discordbot.dm import ledger as dm_ledger
from discordbot.live.messages import (
    EDIT_LEASE,
    _expirable,
    claim_live_edit,
    expire_live_messages,
    finish_live_edit,
    invalidate_live_messages,
    invalidate_live_subjects,
    reschedule_live_subject,
    track_message,
)
from discordbot.live.renderers import (
    RENDERERS,
    RETENTION,
    event_reminder_expiry,
    live_message_expiry,
)
from discordbot.models import (
    DiscordDM,
    DMKind,
    DMStatus,
    DMSubject,
    LiveDiscordMessage,
    LiveMessageState,
)
from discordbot.payloads import live_component_digest
from events.models import Event
from events.tests.base import EventTestCase


@override_settings(TEST=False)
class LiveMessageTests(TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                "discordbot.live.renderers.RETENTION",
                {"event_signup_reminder": lambda _id, now: now + timedelta(days=30)},
            )
        )
        self.render = self.enterContext(
            patch("discordbot.live.renderers.render_live_message")
        )
        self.render.return_value = {
            "components": [{"type": 10, "content": "1 signed up"}]
        }

    def track(self, message_id="101", renderer="event_signup_reminder", subject_id=1):
        return track_message(
            renderer=renderer,
            subject_id=subject_id,
            channel_id="123",
            message_id=message_id,
        )

    def test_enrollment_uses_confirmed_send_hash_and_still_reconciles_drift(self):
        digest = live_component_digest(self.render.return_value["components"])
        track_message(
            renderer="event_signup_reminder",
            subject_id=1,
            channel_id="123",
            message_id="101",
            initial_digest=digest,
        )
        self.assertIsNone(claim_live_edit())
        reconciled = LiveDiscordMessage.objects.get(message_id="101")
        self.assertIsNone(reconciled.last_edited_at)
        self.assertEqual(reconciled.applied_revision, 1)
        track_message(
            renderer="event_signup_reminder",
            subject_id=1,
            channel_id="123",
            message_id="102",
            initial_digest=digest,
        )
        self.render.return_value = {
            "components": [{"type": 10, "content": "changed during send"}]
        }
        self.assertEqual(claim_live_edit()["message_id"], "102")

    def test_unknown_renderer_cannot_enroll(self):
        with self.assertRaisesRegex(ValueError, "unknown live message renderer"):
            self.track(renderer="misspelling")

    def test_same_receipt_is_idempotent_and_cannot_be_retargeted(self):
        row = self.track()
        invalidate_live_messages(row.renderer, row.subject_id)
        self.assertEqual(self.track().revision, 2)
        with self.assertRaises(ValueError):
            self.track(subject_id=9)
        with self.assertRaises(ValueError):
            self.track(message_id="test-fake-message-id")

    def test_bulk_invalidation_scopes_renderer_and_subject_and_rolls_back(self):
        self.enterContext(
            patch.dict("discordbot.live.renderers.RENDERERS", {"other": self.render})
        )
        a, b, c = (
            self.track(),
            self.track("102", subject_id=2),
            self.track("103", renderer="other"),
        )
        self.track("104", subject_id=3)
        selected = LiveDiscordMessage.objects.filter(pk__in=[a.pk, b.pk]).values_list(
            "subject_id", flat=True
        )
        self.assertEqual(invalidate_live_subjects(a.renderer, selected), 2)
        with transaction.atomic():
            invalidate_live_messages(a.renderer, 1)
            transaction.set_rollback(True)
        revisions = list(
            LiveDiscordMessage.objects.order_by("pk").values_list("revision", flat=True)
        )
        self.assertEqual(revisions, [2, 2, 1, 1])
        self.assertEqual(c.revision, 1)

    def test_change_during_patch_survives_ack_and_is_rendered_before_reclaim(self):
        row = self.track()
        first = claim_live_edit()
        self.assertEqual(first["message_id"], row.message_id)
        self.assertIsNone(claim_live_edit())
        for _ in range(2):
            invalidate_live_messages(row.renderer, row.subject_id)
        self.assertTrue(finish_live_edit(row.pk, first["token"], "edited"))
        row.refresh_from_db()
        self.assertEqual((row.revision, row.applied_revision), (3, 1))
        self.render.return_value = {
            "components": [{"type": 10, "content": "3 signed up"}]
        }
        last = claim_live_edit()
        self.assertEqual(last["payload"], self.render.return_value)
        self.assertTrue(finish_live_edit(row.pk, last["token"], "edited"))
        self.assertIsNone(claim_live_edit())
        row.refresh_from_db()
        self.assertEqual(row.applied_revision, 3)

    def test_noop_still_advances_revision_and_drains_next_row(self):
        row = self.track()
        first = claim_live_edit()
        finish_live_edit(row.pk, first["token"], "edited")
        row.refresh_from_db()
        edited_at = row.last_edited_at
        invalidate_live_messages(row.renderer, row.subject_id)
        other = self.track(message_id="102", subject_id=2)
        self.assertEqual(claim_live_edit()["id"], other.pk)
        row.refresh_from_db()
        self.assertEqual(row.applied_revision, 2)
        self.assertIsNone(row.next_attempt_at)
        self.assertEqual(row.last_edited_at, edited_at)

    def test_unchanged_components_during_edit_do_not_trigger_another_patch(self):
        row = self.track()
        claim = claim_live_edit()
        invalidate_live_messages(row.renderer, row.subject_id)
        self.assertTrue(finish_live_edit(row.pk, claim["token"], "edited"))
        row.refresh_from_db()
        edited_at = row.last_edited_at
        self.assertEqual(row.applied_revision, 1)
        self.assertIsNone(claim_live_edit())
        row.refresh_from_db()
        self.assertEqual(row.applied_revision, row.revision)
        self.assertEqual(row.last_edited_at, edited_at)
        self.assertIsNone(row.next_attempt_at)

    def test_uncertain_patch_reconciled_on_expired_lease_and_stale_ack_fenced(self):
        row = self.track()
        a = claim_live_edit()
        finish_live_edit(row.pk, a["token"], "edited")
        invalidate_live_messages(row.renderer, row.subject_id)
        initial = self.render.return_value
        self.render.return_value = {"components": [{"type": 10, "content": "now 2"}]}
        expired = claim_live_edit()
        LiveDiscordMessage.objects.filter(pk=row.pk).update(
            next_attempt_at=timezone.now() - EDIT_LEASE
        )
        # The abandoned worker might have delivered "now 2". Even if the source
        # changes back, issue a real PATCH before recording the new snapshot.
        self.render.return_value = initial
        invalidate_live_messages(row.renderer, row.subject_id)
        recovered = claim_live_edit()
        self.assertNotEqual(recovered["token"], expired["token"])
        self.assertEqual(recovered["payload"], initial)
        self.assertFalse(
            finish_live_edit(row.pk, expired["token"], "missing", error_code=10008)
        )
        self.assertTrue(finish_live_edit(row.pk, recovered["token"], "edited"))

    def test_late_success_from_expired_worker_triggers_a_corrective_patch(self):
        row = self.track()
        expired = claim_live_edit()
        LiveDiscordMessage.objects.filter(pk=row.pk).update(
            next_attempt_at=timezone.now() - EDIT_LEASE
        )
        self.render.return_value = {"components": [{"type": 10, "content": "latest"}]}
        current = claim_live_edit()
        self.assertFalse(finish_live_edit(row.pk, expired["token"], "edited"))
        self.assertTrue(finish_live_edit(row.pk, current["token"], "edited"))
        repair = claim_live_edit()
        self.assertEqual(repair["payload"], self.render.return_value)
        self.assertNotEqual(repair["token"], current["token"])
        self.assertTrue(finish_live_edit(row.pk, repair["token"], "edited"))
        self.assertIsNone(claim_live_edit())

    def test_late_success_while_rendering_unchanged_components_forces_repair(self):
        row = self.track()
        expired = claim_live_edit()
        LiveDiscordMessage.objects.filter(pk=row.pk).update(
            next_attempt_at=timezone.now() - EDIT_LEASE
        )
        self.render.return_value = {"components": [{"type": 10, "content": "latest"}]}
        current = claim_live_edit()
        self.assertTrue(finish_live_edit(row.pk, current["token"], "edited"))
        invalidate_live_messages(row.renderer, row.subject_id)

        def render_during_late_ack(*args):
            self.render.side_effect = None
            self.assertFalse(finish_live_edit(row.pk, expired["token"], "edited"))
            return self.render.return_value

        self.render.side_effect = render_during_late_ack
        repair = claim_live_edit()
        self.assertEqual(repair["payload"], current["payload"])
        self.assertTrue(finish_live_edit(row.pk, repair["token"], "edited"))
        self.assertIsNone(claim_live_edit())

    def test_retry_preserves_discord_delay_across_invalidations_and_other_work_continues(
        self,
    ):
        row = self.track()
        first = claim_live_edit()
        before = timezone.now()
        self.assertTrue(
            finish_live_edit(
                row.pk, first["token"], "retry", error_code=20028, retry_after=120.5
            )
        )
        row.refresh_from_db()
        deadline = row.next_attempt_at
        self.assertGreaterEqual(deadline, before + timedelta(seconds=120.5))
        invalidate_live_messages(row.renderer, row.subject_id)
        self.assertIsNone(claim_live_edit())
        row.refresh_from_db()
        self.assertEqual(row.next_attempt_at, deadline)
        self.assertEqual(row.error_code, 20028)
        other = self.track("102")
        self.assertEqual(claim_live_edit()["id"], other.pk)

    def test_nonexistent_subject_and_render_failure_do_not_block_later_deliveries(self):
        gone, temporary, ready = self.track(), self.track("102"), self.track("103")
        self.render.side_effect = [
            None,
            RuntimeError("database unavailable"),
            self.render.return_value,
        ]
        self.assertEqual(claim_live_edit()["id"], ready.pk)
        gone.refresh_from_db()
        temporary.refresh_from_db()
        self.assertEqual(gone.state, "source_gone")
        self.assertEqual(temporary.state, "active")
        self.assertGreater(temporary.next_attempt_at, timezone.now())

    def test_missing_address_is_never_requeued_and_receipt_survives(self):
        row = self.track()
        claim = claim_live_edit()
        self.assertFalse(finish_live_edit(row.pk, str(uuid4()), "missing"))
        self.assertTrue(
            finish_live_edit(row.pk, claim["token"], "missing", error_code=10008)
        )
        self.assertEqual(invalidate_live_messages(row.renderer, row.subject_id), 0)
        row.refresh_from_db()
        self.assertEqual((row.state, row.error_code), ("missing", 10008))
        self.assertIsNone(claim_live_edit())

    def test_blocked_edit_waits_for_relevant_change_and_then_retries(self):
        row = self.track()
        claim = claim_live_edit()
        self.assertTrue(
            finish_live_edit(row.pk, claim["token"], "blocked", error_code=50013)
        )
        self.assertIsNone(claim_live_edit())
        row.refresh_from_db()
        self.assertEqual((row.state, row.error_code), ("blocked", 50013))
        self.assertEqual(invalidate_live_messages(row.renderer, row.subject_id + 1), 0)
        self.assertEqual(invalidate_live_messages(row.renderer, row.subject_id), 1)
        self.assertEqual(claim_live_edit()["id"], row.pk)

    def test_blocked_old_revision_does_not_strand_an_in_flight_change(self):
        row = self.track()
        claim = claim_live_edit()
        invalidate_live_messages(row.renderer, row.subject_id)
        self.render.return_value = {
            "components": [{"type": 10, "content": "fixed layout"}]
        }
        self.assertTrue(
            finish_live_edit(row.pk, claim["token"], "blocked", error_code=50035)
        )
        retry = claim_live_edit()
        self.assertEqual(retry["payload"], self.render.return_value)
        self.assertTrue(finish_live_edit(row.pk, retry["token"], "edited"))
        self.assertIsNone(claim_live_edit())

    def test_invalidation_skips_expired_active_and_blocked_rows(self) -> None:
        active, blocked = self.track(), self.track("102")
        past = timezone.now() - timedelta(minutes=1)
        LiveDiscordMessage.objects.filter(pk=active.pk).update(
            next_attempt_at=None, expires_at=past
        )
        LiveDiscordMessage.objects.filter(pk=blocked.pk).update(
            state="blocked", next_attempt_at=None, expires_at=past
        )
        self.assertEqual(invalidate_live_messages(active.renderer, 1), 0)
        rows = LiveDiscordMessage.objects.order_by("pk").values_list(
            "revision", "state", "next_attempt_at"
        )
        self.assertEqual(list(rows), [(1, "active", None), (1, "blocked", None)])

    def test_claim_skips_expired_due_row_and_returns_next(self) -> None:
        expired, ready = self.track(), self.track("102")
        now = timezone.now()
        LiveDiscordMessage.objects.filter(pk=expired.pk).update(
            next_attempt_at=now - timedelta(minutes=5),
            expires_at=now - timedelta(minutes=1),
        )
        LiveDiscordMessage.objects.filter(pk=ready.pk).update(
            next_attempt_at=now - timedelta(minutes=1)
        )
        self.assertEqual(claim_live_edit()["id"], ready.pk)
        expired.refresh_from_db()
        self.assertIsNone(expired.lease_token)

    def test_row_expiring_between_scan_iterations_is_not_claimed(self) -> None:
        digest = live_component_digest(self.render.return_value["components"])
        noop = track_message(
            renderer="event_signup_reminder",
            subject_id=1,
            channel_id="123",
            message_id="101",
            initial_digest=digest,
        )
        expiring = self.track("102")
        t1 = timezone.now()
        t2 = t1 + timedelta(seconds=10)
        LiveDiscordMessage.objects.filter(pk=noop.pk).update(
            next_attempt_at=t1 - timedelta(minutes=2)
        )
        LiveDiscordMessage.objects.filter(pk=expiring.pk).update(
            next_attempt_at=t1 - timedelta(minutes=1),
            expires_at=t1 + timedelta(seconds=5),
        )
        # Iteration 1 and the no-op _finish_success see t1; iteration 2 sees t2.
        clock = iter([t1, t1])
        with patch(
            "discordbot.live.messages.timezone.now",
            side_effect=lambda: next(clock, t2),
        ):
            self.assertIsNone(claim_live_edit())
        noop.refresh_from_db()
        expiring.refresh_from_db()
        self.assertIsNone(noop.next_attempt_at)
        self.assertIsNone(expiring.lease_token)
        self.assertEqual(expiring.next_attempt_at, t1 - timedelta(minutes=1))

    def test_in_flight_lease_crossing_expiry_is_acknowledged(self) -> None:
        row = self.track()
        claim = claim_live_edit()
        LiveDiscordMessage.objects.filter(pk=row.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertTrue(finish_live_edit(row.pk, claim["token"], "edited"))
        self.assertIsNone(claim_live_edit())

    def test_late_ack_from_lost_lease_does_not_rearm_expired_row(self) -> None:
        row = self.track()
        old_token = claim_live_edit()["token"]
        LiveDiscordMessage.objects.filter(pk=row.pk).update(
            lease_token=None,
            next_attempt_at=None,
            expires_at=timezone.now() - timedelta(seconds=1),
        )
        before = LiveDiscordMessage.objects.values_list(
            "revision", "applied_hash", "next_attempt_at"
        ).get(pk=row.pk)
        self.assertFalse(finish_live_edit(row.pk, old_token, "edited"))
        after = LiveDiscordMessage.objects.values_list(
            "revision", "applied_hash", "next_attempt_at"
        ).get(pk=row.pk)
        self.assertEqual(after, before)


class DeliveredDMEnrollmentTests(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(
            patch.dict(
                "discordbot.live.renderers.RETENTION",
                {"event_signup_reminder": lambda _id, now: now + timedelta(days=30)},
            )
        )

    def deliver(
        self,
        key,
        *,
        enrolled=True,
        status=DMStatus.SENT,
        message_id="100",
        channel_id="200",
        recipient="321",
    ):
        claim = dm_ledger.claim(
            dm_ledger.DMClaim(
                kind=DMKind.SIGNUP_REMINDER,
                idempotency_key=key,
                claim_token="claim",
                discord_user_id=recipient,
                subject_type=DMSubject.EVENT,
                subject_id=12,
                has_components=True,
                context={"live_v2": True} if enrolled else {},
            ),
            now=timezone.now(),
        )
        return dm_ledger.finalize(
            claim.id,
            dm_ledger.DMFinal(
                status=status,
                discord_channel_id=channel_id,
                discord_message_id=message_id,
            ),
            claim_token="claim",
            now=timezone.now(),
        )

    def test_only_opted_in_confirmed_deliveries_with_real_addresses_are_tracked(self):
        row = self.deliver("live")
        self.deliver("legacy", enrolled=False, message_id="101")
        self.deliver("skipped", status=DMStatus.SKIPPED_TEST_MODE, message_id="102")
        self.deliver("fake", message_id="test-fake-message-id")
        self.deliver("no-channel", message_id="103", channel_id="")
        records = list(
            LiveDiscordMessage.objects.values_list("dm_id", "subject_id", "renderer")
        )
        self.assertEqual(records, [(row.pk, 12, "event_signup_reminder")])
        self.assertEqual(DiscordDM.objects.count(), 5)

    @override_settings(
        TEST=True, TEST_DISCORD_USER_ID="321", DISCORD_BOT_TOKEN="unit-test-token"
    )
    def test_test_stack_never_claims_another_recipient_or_unverified_channel(self):
        self.deliver("other", recipient="999")
        allowed = self.deliver("target", message_id="101")
        track_message(
            renderer="event_signup_reminder",
            subject_id=12,
            message_id="103",
            channel_id="202",
        )
        with patch(
            "discordbot.live.renderers.render_live_message",
            return_value={"components": []},
        ):
            with override_settings(DISCORD_BOT_TOKEN=""):
                self.assertIsNone(claim_live_edit())
            self.assertIsNone(claim_live_edit(discord_user_id="999"))
            with override_settings(TEST=False):
                other_claim = claim_live_edit(discord_user_id="999")
                self.assertEqual(other_claim["message_id"], "100")
            claim = claim_live_edit(discord_user_id="321")
            self.assertEqual(claim["message_id"], allowed.discord_message_id)
            self.assertIsNone(claim_live_edit())


class LiveMessageRetentionTests(EventTestCase):
    def track(
        self,
        subject_id: int,
        *,
        message_id: str = "501",
        renderer: str = "event_signup_reminder",
        expires_at: datetime | None = None,
    ) -> LiveDiscordMessage:
        return track_message(
            renderer=renderer,
            subject_id=subject_id,
            channel_id="123",
            message_id=message_id,
            expires_at=expires_at,
        )

    @override_settings(LIVE_MESSAGE_EVENT_GRACE_HOURS=5)
    def test_enrollment_expiry_uses_scheduled_at_plus_grace(self) -> None:
        event = self.make_event()
        row = self.track(event.pk)
        self.assertEqual(row.expires_at, event.scheduled_at + timedelta(hours=5))

    def test_enrollment_expiry_prefers_ends_at(self) -> None:
        start = timezone.now() + timedelta(days=2)
        event = self.make_event(scheduled_at=start, ends_at=start + timedelta(days=3))
        row = self.track(event.pk)
        self.assertEqual(row.expires_at, event.ends_at + timedelta(hours=48))

    def test_missing_event_expires_at_enrollment(self) -> None:
        frozen = timezone.now()
        missing = 987654
        with patch("django.utils.timezone.now", return_value=frozen):
            row = self.track(missing)
        self.assertEqual(row.expires_at, frozen)
        self.assertEqual(
            live_message_expiry("event_signup_reminder", missing, now=frozen), frozen
        )

    @override_settings(LIVE_MESSAGE_DEFAULT_TTL_HOURS=3)
    def test_rule_returning_none_falls_back_to_default_ttl(self) -> None:
        now = timezone.now()
        with patch.dict(RETENTION, {"event_signup_reminder": lambda _id, _now: None}):
            expiry = live_message_expiry(
                "event_signup_reminder", self.event.pk, now=now
            )
        self.assertEqual(expiry, now + timedelta(hours=3))

    @override_settings(LIVE_MESSAGE_DEFAULT_TTL_HOURS=3)
    def test_renderer_without_rule_gets_default_ttl(self) -> None:
        frozen = timezone.now()
        with (
            patch.dict(RENDERERS, {"test_renderer": lambda _: None}),
            patch("django.utils.timezone.now", return_value=frozen),
        ):
            row = self.track(1, renderer="test_renderer")
        self.assertEqual(row.expires_at, frozen + timedelta(hours=3))

    def test_reenrollment_keeps_original_expiry(self) -> None:
        event = self.make_event()
        original = self.track(event.pk).expires_at
        Event.objects.filter(pk=event.pk).update(
            scheduled_at=event.scheduled_at + timedelta(days=10)
        )
        self.assertEqual(self.track(event.pk).expires_at, original)
        self.assertEqual(
            LiveDiscordMessage.objects.get(message_id="501").expires_at, original
        )

    def test_explicit_expires_at_wins(self) -> None:
        explicit = timezone.now() + timedelta(minutes=7)
        row = self.track(self.event.pk, expires_at=explicit)
        self.assertEqual(row.expires_at, explicit)

    def test_expiry_clamps_instead_of_overflowing(self) -> None:
        ceiling = datetime.max.replace(tzinfo=UTC)
        self.assertEqual(
            event_reminder_expiry(ceiling - timedelta(hours=1), None), ceiling
        )

    def test_org_rename_does_not_bump_expired_rows(self) -> None:
        fresh, stale = self.make_event(), self.make_event()
        self.track(fresh.pk, message_id="601")
        self.track(stale.pk, message_id="602")
        LiveDiscordMessage.objects.filter(message_id="602").update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        self.org.name = "Renamed Event Org"
        self.org.save(update_fields=["name"])
        revisions = dict(
            LiveDiscordMessage.objects.values_list("message_id", "revision")
        )
        self.assertEqual(revisions, {"601": 2, "602": 1})


@override_settings(TEST=False)
class LiveExpiryFixture(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(
            patch.dict(
                "discordbot.live.renderers.RETENTION",
                {"event_signup_reminder": lambda _id, now: now + timedelta(days=30)},
            )
        )
        self.render = self.enterContext(
            patch("discordbot.live.renderers.render_live_message")
        )
        self.render.return_value = {
            "components": [{"type": 10, "content": "1 signed up"}]
        }
        self.now = timezone.now()
        self.past = self.now - timedelta(minutes=5)

    def make(self, message_id: str, **fields: object) -> LiveDiscordMessage:
        row = track_message(
            renderer="event_signup_reminder",
            subject_id=1,
            channel_id="123",
            message_id=message_id,
        )
        if fields:
            LiveDiscordMessage.objects.filter(pk=row.pk).update(**fields)
            row.refresh_from_db()
        return row


class LiveMessageSweepTests(LiveExpiryFixture):
    def test_sweep_flips_past_window_active_and_blocked_rows(self) -> None:
        active = self.make("101", expires_at=self.past)
        blocked = self.make(
            "102",
            expires_at=self.past,
            state=LiveMessageState.BLOCKED,
            next_attempt_at=None,
        )
        self.assertEqual(expire_live_messages(now=self.now), 2)
        for row in (active, blocked):
            row.refresh_from_db()
            self.assertEqual(row.state, LiveMessageState.EXPIRED)
            self.assertIsNone(row.next_attempt_at)

    def test_sweep_leaves_in_flight_lease_alone(self) -> None:
        deadline = self.now + timedelta(minutes=2)
        token = uuid4()
        row = self.make(
            "101", expires_at=self.past, lease_token=token, next_attempt_at=deadline
        )
        self.assertEqual(expire_live_messages(now=self.now), 0)
        row.refresh_from_db()
        self.assertEqual(row.state, LiveMessageState.ACTIVE)
        self.assertEqual(row.lease_token, token)
        self.assertEqual(row.next_attempt_at, deadline)

    def test_sweep_clears_lapsed_lease_and_its_applied_hash(self) -> None:
        forensics = {
            "failures": 3,
            "error_code": 50013,
            "revision": 7,
            "applied_revision": 5,
        }
        leased = self.make(
            "101",
            expires_at=self.past,
            lease_token=uuid4(),
            lease_hash="pending",
            applied_hash="old",
            next_attempt_at=self.past,
            **forensics,
        )
        unleased = self.make(
            "102", expires_at=self.past, applied_hash="kept", **forensics
        )
        self.assertEqual(expire_live_messages(now=self.now), 2)
        leased.refresh_from_db()
        unleased.refresh_from_db()
        self.assertEqual(leased.state, LiveMessageState.EXPIRED)
        self.assertIsNone(leased.lease_token)
        self.assertEqual(leased.lease_hash, "")
        self.assertEqual(leased.applied_hash, "")
        self.assertEqual(unleased.state, LiveMessageState.EXPIRED)
        self.assertEqual(unleased.applied_hash, "kept")
        for row in (leased, unleased):
            for field, value in forensics.items():
                self.assertEqual(getattr(row, field), value, field)

    def test_sweep_ignores_terminal_null_and_future_rows(self) -> None:
        future = self.now + timedelta(days=1)
        expected = {
            "101": self.make(
                "101", expires_at=self.past, state=LiveMessageState.MISSING
            ),
            "102": self.make(
                "102", expires_at=self.past, state=LiveMessageState.SOURCE_GONE
            ),
            "103": self.make("103", expires_at=None),
            "104": self.make("104", expires_at=future),
        }
        self.assertEqual(expire_live_messages(now=self.now), 0)
        for message_id, before in expected.items():
            after = LiveDiscordMessage.objects.get(message_id=message_id)
            self.assertEqual(
                (after.state, after.next_attempt_at, after.expires_at),
                (before.state, before.next_attempt_at, before.expires_at),
            )

    def test_sweep_batches_until_drained(self) -> None:
        for index in range(5):
            self.make(str(101 + index), expires_at=self.past)
        self.assertEqual(expire_live_messages(now=self.now, batch=2), 5)
        self.assertFalse(
            LiveDiscordMessage.objects.exclude(state=LiveMessageState.EXPIRED).exists()
        )

    def test_sweep_caps_batches_per_call(self) -> None:
        for index in range(5):
            self.make(str(101 + index), expires_at=self.past)
        with patch("discordbot.live.messages.EXPIRE_MAX_BATCHES", 2):
            self.assertEqual(expire_live_messages(now=self.now, batch=2), 4)
        self.assertEqual(
            LiveDiscordMessage.objects.filter(state=LiveMessageState.ACTIVE).count(), 1
        )

    @skipUnless(connection.vendor == "sqlite", "SQLite query plan")
    def test_sweep_select_uses_expiry_index(self) -> None:
        sql, params = (
            _expirable(self.now)
            .order_by("expires_at", "pk")
            .values_list("pk", flat=True)[:500]
            .query.sql_with_params()
        )
        with connection.cursor() as cursor:
            cursor.execute(f"EXPLAIN QUERY PLAN {sql}", params)
            plan = " ".join(str(part) for row in cursor.fetchall() for part in row)
        self.assertIn("discord_live_expiry_idx", plan)

    def test_sweep_logs_only_when_rows_expired(self) -> None:
        log = self.enterContext(patch("discordbot.live.messages.log"))
        self.assertEqual(expire_live_messages(now=self.now), 0)
        log.info.assert_not_called()
        self.make("101", expires_at=self.past)
        self.make("102", expires_at=self.past)
        self.assertEqual(expire_live_messages(now=self.now), 2)
        log.info.assert_called_once_with(
            "live_messages_expired",
            system="discord",
            subsystem="live_messages",
            count=2,
        )

    def test_sweep_update_refences_rows_leased_after_select(self) -> None:
        row = self.make("101", expires_at=self.past, next_attempt_at=self.past)
        deadline = self.now + timedelta(minutes=1)
        token = uuid4()
        calls = 0

        def racing_expirable(now: datetime):
            nonlocal calls
            calls += 1
            if calls == 2:
                LiveDiscordMessage.objects.filter(pk=row.pk).update(
                    lease_token=token, next_attempt_at=deadline
                )
            return _expirable(now)

        with patch("discordbot.live.messages._expirable", racing_expirable):
            self.assertEqual(expire_live_messages(now=self.now), 0)
        self.assertGreaterEqual(calls, 2)
        row.refresh_from_db()
        self.assertEqual(row.state, LiveMessageState.ACTIVE)
        self.assertEqual(row.lease_token, token)
        self.assertEqual(row.next_attempt_at, deadline)

    def test_late_ack_after_sweep_is_rejected(self) -> None:
        row = self.make("101")
        old_token = claim_live_edit()["token"]
        LiveDiscordMessage.objects.filter(pk=row.pk).update(
            next_attempt_at=self.past, expires_at=self.past
        )
        revision = LiveDiscordMessage.objects.get(pk=row.pk).revision
        self.assertEqual(expire_live_messages(now=self.now), 1)
        self.assertFalse(finish_live_edit(row.pk, old_token, "edited"))
        self.assertFalse(finish_live_edit(row.pk, old_token, "retry"))
        row.refresh_from_db()
        self.assertEqual(row.state, LiveMessageState.EXPIRED)
        self.assertIsNone(row.next_attempt_at)
        self.assertEqual(row.revision, revision)


class LiveMessageRescheduleTests(LiveExpiryFixture):
    def setUp(self) -> None:
        super().setUp()
        self.later = self.now + timedelta(days=3)
        self.floor = self.now + timedelta(hours=48)

    def reschedule(self, expires_at: datetime) -> int:
        return reschedule_live_subject(
            "event_signup_reminder",
            1,
            expires_at,
            now=self.now,
            floor=self.floor,
        )

    def test_extends_open_rows_without_revision_bump(self) -> None:
        inside = self.now + timedelta(hours=1)
        active = self.make("101", expires_at=inside)
        blocked = self.make(
            "102",
            expires_at=inside,
            state=LiveMessageState.BLOCKED,
            next_attempt_at=None,
        )
        self.assertEqual(self.reschedule(self.later), 2)
        for before in (active, blocked):
            after = LiveDiscordMessage.objects.get(pk=before.pk)
            self.assertEqual(after.expires_at, self.later)
            self.assertEqual(
                (after.revision, after.state, after.next_attempt_at),
                (before.revision, before.state, before.next_attempt_at),
            )

    def test_revives_expired_rows_when_window_open(self) -> None:
        row = self.make(
            "101",
            expires_at=self.past,
            state=LiveMessageState.EXPIRED,
            next_attempt_at=None,
        )
        self.assertEqual(self.reschedule(self.later), 1)
        after = LiveDiscordMessage.objects.get(pk=row.pk)
        self.assertEqual(after.state, LiveMessageState.ACTIVE)
        self.assertEqual(after.revision, row.revision + 1)
        self.assertEqual(after.next_attempt_at, self.now)
        self.assertEqual(after.expires_at, self.later)

    def test_unswept_past_window_rows_are_caught_up_like_expired(self) -> None:
        active = self.make("101", expires_at=self.past, next_attempt_at=None)
        blocked = self.make(
            "102",
            expires_at=self.past,
            state=LiveMessageState.BLOCKED,
            next_attempt_at=None,
        )
        self.assertEqual(self.reschedule(self.later), 2)
        for before in (active, blocked):
            after = LiveDiscordMessage.objects.get(pk=before.pk)
            self.assertEqual(after.state, LiveMessageState.ACTIVE)
            self.assertEqual(after.revision, before.revision + 1)
            self.assertEqual(after.next_attempt_at, self.now)
            self.assertEqual(after.expires_at, self.later)

    def test_frozen_rows_stay_frozen_when_new_window_already_past(self) -> None:
        expired = self.make(
            "101",
            expires_at=self.past,
            state=LiveMessageState.EXPIRED,
            next_attempt_at=None,
        )
        unswept = self.make("102", expires_at=self.past)
        self.assertEqual(self.reschedule(self.now - timedelta(days=1)), 0)
        for before in (expired, unswept):
            after = LiveDiscordMessage.objects.get(pk=before.pk)
            self.assertEqual(
                (after.state, after.revision, after.expires_at, after.next_attempt_at),
                (
                    before.state,
                    before.revision,
                    before.expires_at,
                    before.next_attempt_at,
                ),
            )

    def test_open_rows_clamped_to_floor_when_new_window_already_past(self) -> None:
        active = self.make("101", expires_at=self.later)
        blocked = self.make(
            "102",
            expires_at=None,
            state=LiveMessageState.BLOCKED,
            next_attempt_at=None,
        )
        self.assertEqual(self.reschedule(self.now - timedelta(days=10)), 2)
        for before in (active, blocked):
            after = LiveDiscordMessage.objects.get(pk=before.pk)
            self.assertEqual(after.expires_at, self.floor)
            self.assertEqual(
                (after.revision, after.state, after.next_attempt_at),
                (before.revision, before.state, before.next_attempt_at),
            )

    def test_missing_and_source_gone_never_touched(self) -> None:
        rows = [
            self.make("101", expires_at=self.past, state=LiveMessageState.MISSING),
            self.make("102", expires_at=self.later, state=LiveMessageState.SOURCE_GONE),
            self.make("103", expires_at=self.past, subject_id=2),
        ]
        self.assertEqual(self.reschedule(self.later), 0)
        self.assertEqual(self.reschedule(self.now - timedelta(days=10)), 0)
        for before in rows:
            after = LiveDiscordMessage.objects.get(pk=before.pk)
            self.assertEqual(
                (after.state, after.revision, after.expires_at, after.next_attempt_at),
                (
                    before.state,
                    before.revision,
                    before.expires_at,
                    before.next_attempt_at,
                ),
            )

    def test_lease_token_and_deadline_preserved_on_extend_and_catch_up(self) -> None:
        deadline = self.now + timedelta(minutes=2)
        open_token, frozen_token = uuid4(), uuid4()
        extended = self.make(
            "101",
            expires_at=self.now + timedelta(hours=1),
            lease_token=open_token,
            next_attempt_at=deadline,
        )
        caught_up = self.make(
            "102",
            expires_at=self.past,
            lease_token=frozen_token,
            next_attempt_at=deadline,
        )
        LiveDiscordMessage.objects.filter(pk=caught_up.pk).update(
            lease_revision=caught_up.revision
        )
        self.assertEqual(self.reschedule(self.later), 2)
        extended.refresh_from_db()
        caught_up.refresh_from_db()
        self.assertEqual(
            (extended.lease_token, extended.next_attempt_at), (open_token, deadline)
        )
        self.assertEqual(
            (caught_up.lease_token, caught_up.next_attempt_at),
            (frozen_token, deadline),
        )
        self.assertEqual(caught_up.state, LiveMessageState.ACTIVE)
        self.assertTrue(finish_live_edit(caught_up.pk, str(frozen_token), "edited"))
        caught_up.refresh_from_db()
        self.assertIsNone(caught_up.lease_token)
        self.assertIsNotNone(caught_up.next_attempt_at)

    def test_lapsed_lease_swept_then_revived_claim_patches(self) -> None:
        digest = live_component_digest(self.render.return_value["components"])
        row = self.make(
            "101",
            expires_at=self.past,
            applied_hash=digest,
            lease_token=uuid4(),
            next_attempt_at=self.past,
        )
        self.assertEqual(expire_live_messages(now=self.now), 1)
        self.assertEqual(self.reschedule(self.later), 1)
        claim = claim_live_edit()
        self.assertIsInstance(claim, dict)
        self.assertEqual(claim["id"], row.pk)
        self.assertEqual(claim["payload"], self.render.return_value)
