from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from events.constants import EventState
from events.models import Event
from org.conduct.constants import Outcome
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import Organization, OrgUser
from org.models_conduct import AttendanceOutcome
from surveys.services.audience import eligible_user_ids


class AudienceTests(TestCase):
    def setUp(self) -> None:
        self.now = timezone.now()
        self.admin = CustomUser.objects.create_user(username="survey-admin")
        self.player = CustomUser.objects.create_user(username="survey-player")
        self.helper = CustomUser.objects.create_user(username="survey-helper")
        self.org = Organization.objects.create(name="Survey org", owner=self.admin)
        self.event = Event.objects.create(
            name="Survey event",
            organization=self.org,
            created_by=self.admin,
            scheduled_at=self.now - timedelta(days=1),
            state=EventState.COMPLETED,
            host=self.player,
            conduct_finalized_at=self.now,
        )
        self.event.helpers.add(self.player, self.helper)
        set_org_feature(self.org, FeatureKey.CONDUCT, enabled=True, actor=self.admin)
        self.attendance(self.player)

    def attendance(self, user: CustomUser, **kwargs: object) -> AttendanceOutcome:
        member, _ = OrgUser.objects.get_or_create(organization=self.org, user=user)
        return AttendanceOutcome.objects.create(
            organization=self.org,
            org_user=member,
            event=self.event,
            event_name=self.event.name,
            event_starts_at=self.event.scheduled_at,
            outcome=Outcome.ATTENDED,
            finalized_at=self.now,
            **kwargs,
        )

    def test_actual_attendance_and_staff_overlap_dedupe(self) -> None:
        self.assertEqual(
            eligible_user_ids(self.event, audience="attendees"), {self.player.pk}
        )
        self.assertEqual(
            eligible_user_ids(self.event, audience="staff"),
            {self.player.pk, self.helper.pk},
        )
        self.assertEqual(
            eligible_user_ids(self.event, audience="both"),
            {self.player.pk, self.helper.pk},
        )

    def test_conduct_disabled_timestamp_is_not_eligibility(self) -> None:
        set_org_feature(self.org, FeatureKey.CONDUCT, enabled=False, actor=self.admin)
        self.assertFalse(eligible_user_ids(self.event, audience="attendees"))
        self.assertFalse(eligible_user_ids(self.event, audience="both"))
        self.assertEqual(
            eligible_user_ids(self.event, audience="staff"),
            {self.player.pk, self.helper.pk},
        )

    def test_pending_voided_unfinalized_and_inactive_excluded(self) -> None:
        row = AttendanceOutcome.objects.get(event=self.event)
        for patch in (
            {"outcome": Outcome.PENDING},
            {"outcome": Outcome.NO_SHOW},
            {"outcome": Outcome.EXCUSED},
            {"voided_at": self.now},
            {"finalized_at": None},
        ):
            with self.subTest(patch=patch):
                AttendanceOutcome.objects.filter(pk=row.pk).update(**patch)
                self.assertFalse(eligible_user_ids(self.event, audience="attendees"))
                AttendanceOutcome.objects.filter(pk=row.pk).update(
                    outcome=Outcome.ATTENDED, voided_at=None, finalized_at=self.now
                )
        CustomUser.objects.filter(pk=self.player.pk).update(is_active=False)
        self.assertFalse(eligible_user_ids(self.event, audience="attendees"))

    def test_scheduled_end_and_other_events_do_not_qualify(self) -> None:
        self.event.state = EventState.IN_PROGRESS
        self.event.save(update_fields=["state"])
        self.assertFalse(eligible_user_ids(self.event, audience="both"))
        self.event.state = EventState.COMPLETED
        self.event.save(update_fields=["state"])
        AttendanceOutcome.objects.filter(event=self.event).update(event=None)
        self.assertFalse(eligible_user_ids(self.event, audience="attendees"))
