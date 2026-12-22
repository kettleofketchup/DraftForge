"""Verify which stored Discord messages an event write wakes up."""

from datetime import datetime, timedelta
from unittest.mock import patch

from django.db import transaction
from django.db.models.signals import post_save
from django.test import override_settings
from django.utils import timezone

from discordbot.live_messages import track_message
from discordbot.live_signals import connect_live_signals
from discordbot.models import LiveDiscordMessage, LiveMessageState
from events.constants import EventState, SignupStatus
from events.models import Event, EventSignup
from events.tests.base import EventTestCase
from org.models import Organization


@override_settings(TEST=False)
class LiveSignalTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sibling = self.make_event()
        other_org = Organization.objects.create(name="Other organization")
        self.other = self.make_event(organization=other_org)
        for event in (self.event, self.sibling, self.other):
            track_message(
                renderer="event_signup_reminder",
                subject_id=event.pk,
                channel_id="100",
                message_id=str(500 + event.pk),
            )

    def revisions(self) -> list[int]:
        return list(
            LiveDiscordMessage.objects.order_by("pk").values_list("revision", flat=True)
        )

    def row(self) -> LiveDiscordMessage:
        return LiveDiscordMessage.objects.get(subject_id=self.event.pk)

    def freeze_row(self, state: str) -> LiveDiscordMessage:
        LiveDiscordMessage.objects.filter(subject_id=self.event.pk).update(
            state=state,
            expires_at=timezone.now() - timedelta(hours=1),
            next_attempt_at=None,
        )
        return self.row()

    def reschedule(self, scheduled_at: datetime) -> None:
        self.event.scheduled_at = scheduled_at
        self.event.save(update_fields=["scheduled_at", "updated_at"])

    def test_reschedule_recomputes_expiry_and_invalidates_in_one_save(self):
        before = self.freeze_row(LiveMessageState.EXPIRED)
        later = timezone.now() + timedelta(days=10)
        self.reschedule(later)
        row = self.row()
        self.assertEqual(row.state, LiveMessageState.ACTIVE)
        self.assertEqual(row.expires_at, later + timedelta(hours=48))
        self.assertEqual(row.revision, before.revision + 2)
        self.assertIsNotNone(row.next_attempt_at)

    def test_ends_at_only_save_extends_without_revision_bump(self):
        before = self.row()
        self.event.ends_at = self.event.scheduled_at + timedelta(hours=3)
        self.event.save(update_fields=["ends_at", "updated_at"])
        row = self.row()
        self.assertEqual(row.expires_at, self.event.ends_at + timedelta(hours=48))
        self.assertEqual(row.revision, before.revision)
        self.assertEqual(row.state, before.state)
        self.assertEqual(row.next_attempt_at, before.next_attempt_at)

    def test_ends_at_only_extension_catches_up_unswept_row(self):
        before = self.freeze_row(LiveMessageState.ACTIVE)
        self.event.ends_at = self.event.scheduled_at + timedelta(hours=3)
        self.event.save(update_fields=["ends_at", "updated_at"])
        row = self.row()
        self.assertEqual(row.state, LiveMessageState.ACTIVE)
        self.assertEqual(row.expires_at, self.event.ends_at + timedelta(hours=48))
        self.assertEqual(row.revision, before.revision + 1)
        self.assertIsNotNone(row.next_attempt_at)

    def test_recompute_reads_committed_schedule_not_stale_instance(self):
        stale = Event.objects.nocache().get(pk=self.event.pk)
        fresh = Event.objects.nocache().get(pk=self.event.pk)
        fresh.ends_at = fresh.scheduled_at + timedelta(hours=5)
        fresh.save(update_fields=["ends_at", "updated_at"])
        stale.scheduled_at = stale.scheduled_at + timedelta(hours=1)
        stale.save(update_fields=["scheduled_at", "updated_at"])
        self.assertEqual(self.row().expires_at, fresh.ends_at + timedelta(hours=48))

    def test_moving_far_into_the_past_keeps_rows_open_one_grace(self):
        LiveDiscordMessage.objects.filter(subject_id=self.event.pk).update(
            next_attempt_at=None
        )
        before = self.row()
        start = timezone.now()
        self.reschedule(start - timedelta(days=10))
        end = timezone.now()
        row = self.row()
        assert row.expires_at is not None
        self.assertGreaterEqual(row.expires_at, start + timedelta(hours=48))
        self.assertLessEqual(row.expires_at, end + timedelta(hours=48))
        self.assertEqual(row.state, LiveMessageState.ACTIVE)
        self.assertEqual(row.revision, before.revision + 1)
        self.assertIsNotNone(row.next_attempt_at)

    def test_later_saves_do_not_extend_past_window_floor(self):
        self.reschedule(timezone.now() - timedelta(days=10))
        floored = self.row().expires_at
        self.event.name = "Renamed"
        self.event.save()
        self.reschedule(self.event.scheduled_at - timedelta(days=1))
        self.assertEqual(self.row().expires_at, floored)

    def test_moving_into_the_past_never_extends_a_shorter_window(self):
        soon = timezone.now() + timedelta(hours=1)
        LiveDiscordMessage.objects.filter(subject_id=self.event.pk).update(
            expires_at=soon
        )
        self.reschedule(timezone.now() - timedelta(days=10))
        self.assertEqual(self.row().expires_at, soon)

    def test_full_save_recomputes(self):
        later = timezone.now() + timedelta(days=12)
        self.event.scheduled_at = later
        self.event.save()
        self.assertEqual(self.row().expires_at, later + timedelta(hours=48))

    def test_unrelated_raw_and_create_saves_skip_recompute(self):
        with patch(
            "discordbot.live_signals.reschedule_live_subject", create=True
        ) as recompute:
            self.event.name = "Renamed"
            self.event.save(update_fields=["name"])
            post_save.send(
                Event,
                instance=self.event,
                raw=True,
                created=False,
                update_fields=None,
                using="default",
            )
            self.make_event()
        recompute.assert_not_called()

    def test_recompute_rolls_back_with_source_write(self):
        before = self.freeze_row(LiveMessageState.EXPIRED)
        later = timezone.now() + timedelta(days=10)
        with transaction.atomic():
            self.reschedule(later)
            inside = self.row()
            self.assertEqual(inside.state, LiveMessageState.ACTIVE)
            self.assertEqual(inside.expires_at, later + timedelta(hours=48))
            transaction.set_rollback(True)
        after = self.row()
        self.assertEqual(after.state, before.state)
        self.assertEqual(after.expires_at, before.expires_at)
        self.assertEqual(after.revision, before.revision)

    def test_model_and_organization_updates_follow_field_subscriptions(self):
        connect_live_signals()  # repeated Django app setup must not multiply receivers
        self.event.min_players = 3
        self.event.save(update_fields=["min_players"])
        self.assertEqual(self.revisions(), [1, 1, 1])
        self.event.max_players = 20
        self.event.save(update_fields=["max_players"])
        self.assertEqual(self.revisions(), [2, 1, 1])
        self.org.name = "New club name"
        self.org.save(update_fields=["name"])
        self.assertEqual(self.revisions(), [3, 2, 1])

    def test_signup_partial_save_move_and_delete(self):
        signup = EventSignup.objects.create(
            event=self.event, user=self.admin, status=SignupStatus.RSVP
        )
        self.assertEqual(self.revisions(), [2, 1, 1])
        signup.event = self.sibling
        signup.status = SignupStatus.WAITLISTED
        signup.save(
            update_fields=["status"]
        )  # event assignment still exists only in memory
        self.assertEqual(self.revisions(), [3, 1, 1])
        signup.save(update_fields=["event"])
        self.assertEqual(self.revisions(), [4, 2, 1])
        signup.delete()
        self.assertEqual(self.revisions(), [4, 3, 1])

    def test_stale_signup_delete_wakes_only_the_persisted_event(self):
        signup = EventSignup.objects.create(
            event=self.event, user=self.admin, status=SignupStatus.APPROVED
        )
        stale = EventSignup.objects.get(pk=signup.pk)
        moved = EventSignup.objects.get(pk=signup.pk)
        moved.event = self.sibling
        moved.save(update_fields=["event"])
        self.assertEqual(self.revisions(), [3, 2, 1])

        with transaction.atomic():
            stale.delete()
            self.assertEqual(self.revisions(), [3, 3, 1])
            transaction.set_rollback(True)

        self.assertEqual(self.revisions(), [3, 2, 1])
        self.assertTrue(EventSignup.objects.filter(event=self.sibling).exists())
        signup.delete()
        self.assertFalse(EventSignup.objects.filter(event=self.sibling).exists())
        self.assertEqual(self.revisions(), [3, 3, 1])

    def test_bulk_state_transition_rolls_back_with_dirty_mark(self):
        with transaction.atomic():
            self.event.transition_state(EventState.ROLL_CALL)
            self.assertEqual(self.revisions(), [2, 1, 1])
            transaction.set_rollback(True)
        self.assertEqual(self.revisions(), [1, 1, 1])
        self.assertEqual(
            Event.objects.get(pk=self.event.pk).state, EventState.SIGNUPS_OPEN
        )
        self.event.delete()
        self.assertEqual(self.revisions(), [2, 1, 1])
