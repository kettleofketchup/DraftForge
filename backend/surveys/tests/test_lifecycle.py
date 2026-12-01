from datetime import datetime, timedelta
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from events.completion import close_event
from events.constants import EventState, SignupStatus
from events.event_lifecycle import cancel_event, teardown_event
from events.models import Event, EventSignup
from events.reopen import reopen_event
from org.conduct.finalize import finalize_event_outcomes
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import Organization, OrgApiConnection
from org.standing.registry import override_tracks
from surveys.delivery.queue import queue_response_export
from surveys.models import (
    EventSurvey,
    EventSurveySelectionState,
    SurveyExport,
    SurveyInvitation,
    SurveyResponse,
    SurveyRevision,
)
from surveys.schemas import QuestionnaireBody, SurveyTiming
from surveys.services.lifecycle import (
    accepts_responses,
    close_event_surveys,
    close_survey,
    pause_event,
    reconcile_event,
    set_event_selection,
    set_future_invitations,
    start_delivery,
)
from surveys.services.scheduler import reconcile_due_surveys
from surveys.services.templates import publish_template
from surveys.tests.test_templates import body_data
from surveys.types import SurveyConflict


class LifecycleTests(TestCase):
    def setUp(self) -> None:
        self.now = timezone.now()
        self.admin = CustomUser.objects.create_user(username="lifecycle-admin")
        self.player = CustomUser.objects.create_user(username="lifecycle-player")
        self.org = Organization.objects.create(name="Lifecycle org", owner=self.admin)
        self.event = Event.objects.create(
            name="Lifecycle event",
            organization=self.org,
            created_by=self.admin,
            scheduled_at=self.now - timedelta(days=1),
            state=EventState.COMPLETED,
            host=self.player,
        )
        self.template = publish_template(
            organization_id=self.org.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(body_data()),
            audience="staff",
            timing=SurveyTiming(),
        )
        self.template.enabled = self.template.default_selected = True
        self.template.save()

    def reconcile(self, now: datetime | None = None) -> EventSurvey:
        reconcile_event(event_id=self.event.pk, now=now or self.now)
        return EventSurvey.objects.get(event=self.event, template=self.template)

    def select(self, ids: frozenset[UUID]) -> None:
        set_event_selection(
            event_id=self.event.pk, template_ids=ids, actor=self.admin, now=self.now
        )

    def test_staff_only_opens_without_conduct_with_exclusive_boundary(self) -> None:
        survey = self.reconcile()
        self.assertEqual(survey.state, "open")
        self.assertEqual(survey.closes_at, self.now + timedelta(days=7))
        self.assertEqual(survey.reminder_due_at, self.now + timedelta(days=3))
        self.assertTrue(
            accepts_responses(survey, now=survey.closes_at - timedelta(microseconds=1))
        )
        self.assertFalse(accepts_responses(survey, now=survey.closes_at))
        with self.assertRaises(SurveyConflict):
            self.select(frozenset())

    def test_completion_and_finalization_in_either_order(self) -> None:
        set_org_feature(self.org, FeatureKey.CONDUCT, enabled=True, actor=self.admin)
        self.template.audience = "attendees"
        self.template.save()
        for finalized_first in (True, False):
            with self.subTest(finalized_first=finalized_first):
                event = Event.objects.create(
                    organization=self.org,
                    created_by=self.admin,
                    name="Order event",
                    scheduled_at=self.now,
                    state=EventState.IN_PROGRESS,
                )
                EventSignup.objects.create(
                    event=event, user=self.player, status=SignupStatus.APPROVED
                )
                if finalized_first:
                    finalize_event_outcomes(event, now=self.now, actor=None)
                    self.assertFalse(EventSurvey.objects.filter(event=event).exists())
                with override_tracks():
                    close_event(
                        event,
                        new_state=EventState.COMPLETED,
                        source="admin",
                        actor=self.admin,
                    )
                if not finalized_first:
                    self.assertEqual(
                        EventSurvey.objects.get(event=event).state, "waiting"
                    )
                    finalize_event_outcomes(event, now=self.now, actor=None)
                self.assertEqual(EventSurvey.objects.get(event=event).state, "open")
                self.assertEqual(
                    list(
                        SurveyInvitation.objects.filter(
                            survey__event=event
                        ).values_list("user_id", flat=True)
                    ),
                    [self.player.pk],
                )

    def test_completion_without_selected_templates_does_not_create_guard(self) -> None:
        self.template.default_selected = False
        self.template.save()
        Event.objects.filter(pk=self.event.pk).update(state=EventState.IN_PROGRESS)
        self.event.refresh_from_db()
        close_event(
            self.event,
            new_state=EventState.COMPLETED,
            source="admin",
            actor=self.admin,
        )
        self.assertFalse(EventSurvey.objects.filter(event=self.event).exists())
        self.assertFalse(
            EventSurveySelectionState.objects.filter(event=self.event).exists()
        )

    def test_completion_enrolls_explicit_nondefault_selection(self) -> None:
        self.template.default_selected = False
        self.template.save()
        Event.objects.filter(pk=self.event.pk).update(state=EventState.IN_PROGRESS)
        self.select(frozenset({self.template.pk}))
        self.assertFalse(EventSurvey.objects.filter(event=self.event).exists())
        close_event(
            self.event,
            new_state=EventState.COMPLETED,
            source="admin",
            actor=self.admin,
        )
        self.assertEqual(EventSurvey.objects.get(event=self.event).state, "open")

    def test_completion_with_explicit_empty_selection_does_not_write_guard(
        self,
    ) -> None:
        Event.objects.filter(pk=self.event.pk).update(state=EventState.IN_PROGRESS)
        self.select(frozenset())
        guard = EventSurveySelectionState.objects.get(event=self.event)
        version = guard.version
        close_event(
            self.event,
            new_state=EventState.COMPLETED,
            source="admin",
            actor=self.admin,
        )
        guard.refresh_from_db()
        self.assertEqual(guard.version, version)
        self.assertFalse(EventSurvey.objects.filter(event=self.event).exists())

    def test_recompletion_resumes_instances_when_template_disabled(self) -> None:
        survey = self.reconcile()
        self.template.enabled = False
        self.template.save()
        reopen_event(self.event, actor=self.admin)
        Event.objects.filter(pk=self.event.pk).update(state=EventState.IN_PROGRESS)
        self.event.refresh_from_db()
        close_event(
            self.event,
            new_state=EventState.COMPLETED,
            source="admin",
            actor=self.admin,
        )
        survey.refresh_from_db()
        self.assertEqual(survey.state, "open")
        self.assertEqual(SurveyInvitation.objects.filter(survey=survey).count(), 1)

    def test_disabled_and_explicit_empty_selection(self) -> None:
        self.template.enabled = False
        self.template.save()
        reconcile_event(event_id=self.event.pk, now=self.now)
        self.assertFalse(EventSurvey.objects.exists())
        self.template.enabled = True
        self.template.save()
        self.select(frozenset())
        reconcile_event(event_id=self.event.pk, now=self.now)
        self.assertFalse(EventSurvey.objects.filter(selection_active=True).exists())
        self.assertFalse(
            EventSurveySelectionState.objects.get(event=self.event).delivery_started
        )

    def test_admin_only_and_cross_org_selection(self) -> None:
        with self.assertRaises(PermissionDenied):
            set_event_selection(
                event_id=self.event.pk,
                template_ids=frozenset(),
                actor=self.player,
                now=self.now,
            )
        other_org = Organization.objects.create(name="Other", owner=self.admin)
        self.template.organization = other_org
        self.template.save()
        with self.assertRaises(ValueError):
            self.select(frozenset({self.template.pk}))

    def test_delayed_selection_remains_editable_after_cohort_freeze(self) -> None:
        self.template.timing = SurveyTiming(delay_seconds=86400).model_dump()
        self.template.save()
        survey = self.reconcile()
        self.assertTrue(survey.cohort_frozen)
        self.assertEqual(survey.state, "scheduled")
        invitation = SurveyInvitation.objects.get(survey=survey)
        self.assertFalse(accepts_responses(survey, now=self.now))
        self.select(frozenset())
        survey.refresh_from_db()
        self.assertFalse(survey.selection_active)
        self.assertFalse(accepts_responses(survey, now=self.now + timedelta(days=2)))
        with self.assertRaises(SurveyConflict):
            start_delivery(survey_id=survey.pk, now=self.now + timedelta(days=2))
        invitation.refresh_from_db()
        self.assertEqual(invitation.invitation_fence, 1)
        self.event.helpers.add(self.admin)
        self.select(frozenset({self.template.pk}))
        survey.refresh_from_db()
        self.assertEqual(survey.delivery_due_at, self.now + timedelta(days=1))
        self.assertEqual(
            list(
                SurveyInvitation.objects.filter(survey=survey).values_list(
                    "user_id", flat=True
                )
            ),
            [self.player.pk],
        )
        self.assertEqual(SurveyRevision.objects.filter(survey=survey).count(), 1)

    def test_pause_preserves_clocks_and_deduplication(self) -> None:
        survey = self.reconcile()
        invitation = SurveyInvitation.objects.get(survey=survey)
        invitation.submitted = True
        invitation.reminder_state = "sent"
        invitation.save()
        pause_event(event_id=self.event.pk, now=self.now + timedelta(days=2))
        survey.refresh_from_db()
        self.assertEqual(survey.window_remaining_seconds, 5 * 86400)
        self.assertEqual(survey.reminder_remaining_seconds, 86400)
        self.assertFalse(accepts_responses(survey, now=self.now))
        self.reconcile(self.now + timedelta(days=12))
        survey.refresh_from_db()
        self.assertEqual(survey.closes_at, self.now + timedelta(days=17))
        pause_event(event_id=self.event.pk, now=self.now + timedelta(days=13))
        survey.refresh_from_db()
        self.assertEqual(survey.window_remaining_seconds, 4 * 86400)
        invitation.refresh_from_db()
        self.assertTrue(invitation.submitted)
        self.assertEqual(invitation.reminder_state, "sent")

    def test_scheduled_pause_and_late_worker_do_not_reset_window(self) -> None:
        self.template.timing = SurveyTiming(
            delay_seconds=86400, reminder_after_seconds=None
        ).model_dump()
        self.template.save()
        survey = self.reconcile()
        pause_event(event_id=self.event.pk, now=self.now + timedelta(hours=12))
        self.reconcile(self.now + timedelta(days=2))
        survey.refresh_from_db()
        self.assertEqual(survey.delivery_due_at, self.now + timedelta(days=2, hours=12))
        self.assertIsNone(survey.reminder_due_at)
        reconcile_due_surveys(now=self.now + timedelta(days=20), limit=10)
        survey.refresh_from_db()
        self.assertEqual(survey.state, "closed")
        self.assertFalse(
            EventSurveySelectionState.objects.get(event=self.event).delivery_started
        )

    def test_removed_and_inactive_suppressed_and_new_members_not_added(self) -> None:
        survey = self.reconcile()
        self.event.host = self.admin
        self.event.save(update_fields=["host"])
        self.reconcile(self.now + timedelta(hours=1))
        invitation = SurveyInvitation.objects.get(survey=survey)
        self.assertTrue(invitation.suppressed)
        self.assertEqual(SurveyInvitation.objects.filter(survey=survey).count(), 1)

    def test_future_invitations_independent_from_issued_forms(self) -> None:
        survey = self.reconcile()
        set_future_invitations(
            survey_id=survey.pk, enabled=False, actor=self.admin, now=self.now
        )
        survey.refresh_from_db()
        self.assertFalse(survey.future_invitations)
        self.assertTrue(accepts_responses(survey, now=self.now))

    def test_terminal_close_cancel_and_delete_retain_history(self) -> None:
        connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="Survey receiver",
            outbound_base_url="https://receiver.example",
        )
        self.template.export_connection = connection
        self.template.export_destination = {
            "origin": "https://receiver.example:443",
            "path": "/api/organizations/42/surveys/",
            "remote_organization_id": "42",
        }
        self.template.save()
        survey = self.reconcile()
        response = SurveyResponse.objects.create(
            survey=survey,
            revision=survey.current_revision,
            answers={
                survey.current_revision.body["questions"][0]["id"]: "Useful event"
            },
        )
        delivery_id = queue_response_export(
            response_id=response.pk, connection_id=connection.pk
        )
        close_survey(survey_id=survey.pk, actor=self.admin, now=self.now)
        self.reconcile(self.now + timedelta(days=1))
        survey.refresh_from_db()
        self.assertEqual(survey.state, "closed")
        close_event_surveys(event_id=self.event.pk, reason="deleted", now=self.now)
        teardown_event(self.event, actor=self.admin)
        survey.refresh_from_db()
        self.assertIsNone(survey.event_id)
        self.assertEqual(survey.historical_event_id, self.event.pk)
        self.assertEqual(SurveyInvitation.objects.filter(survey=survey).count(), 1)
        self.assertTrue(SurveyResponse.objects.filter(pk=response.pk).exists())
        self.assertEqual(
            SurveyExport.objects.get(delivery_id=delivery_id).state, "held"
        )

    def test_reopen_and_cancel_service_hooks(self) -> None:
        survey = self.reconcile()
        reopen_event(self.event, actor=self.admin)
        survey.refresh_from_db()
        self.assertEqual(survey.state, "paused")
        cancel_event(self.event, actor=self.admin)
        survey.refresh_from_db()
        self.assertEqual(survey.state, "cancelled")

    def test_delivery_start_denies_expired_and_disabled_future_intents(self) -> None:
        self.template.timing = SurveyTiming(delay_seconds=86400).model_dump()
        self.template.save()
        survey = self.reconcile()
        with self.assertRaises(SurveyConflict):
            start_delivery(survey_id=survey.pk, now=self.now + timedelta(days=8))
        set_future_invitations(
            survey_id=survey.pk, enabled=False, actor=self.admin, now=self.now
        )
        with self.assertRaises(SurveyConflict):
            start_delivery(survey_id=survey.pk, now=self.now + timedelta(days=1))

    def test_bounded_scheduler_does_not_starve_later_instances(self) -> None:
        first = self.reconcile()
        other_event = Event.objects.create(
            organization=self.org,
            created_by=self.admin,
            name="Later event",
            scheduled_at=self.now,
            state=EventState.COMPLETED,
            host=self.player,
        )
        reconcile_event(event_id=other_event.pk, now=self.now + timedelta(hours=1))
        second = EventSurvey.objects.get(event=other_event)
        Event.objects.filter(pk__in=[self.event.pk, other_event.pk]).update(host=None)
        for minute in range(3):
            reconcile_due_surveys(
                now=self.now + timedelta(hours=2, minutes=minute + 1), limit=1
            )
        self.assertFalse(
            SurveyInvitation.objects.filter(
                survey__in=[first, second], suppressed=False
            ).exists()
        )

    def test_recompletion_does_not_enroll_new_defaults_after_delivery_start(
        self,
    ) -> None:
        self.reconcile()
        later = publish_template(
            organization_id=self.org.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(body_data()),
            audience="staff",
            timing=SurveyTiming(),
        )
        later.enabled = later.default_selected = True
        later.save()
        pause_event(event_id=self.event.pk, now=self.now)
        self.reconcile(self.now + timedelta(days=1))
        self.assertEqual(EventSurvey.objects.filter(event=self.event).count(), 1)

    def test_scheduler_never_enrolls_historical_events(self) -> None:
        self.assertEqual(reconcile_due_surveys(now=self.now, limit=10), 0)
        self.assertFalse(EventSurvey.objects.exists())
