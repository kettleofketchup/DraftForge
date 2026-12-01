from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event as ThreadEvent
from unittest.mock import patch

from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone

from app.models import CustomUser
from events.constants import EventState
from events.models import Event
from org.models import Organization
from surveys.models import EventSurvey, EventSurveySelectionState, SurveyInvitation
from surveys.schemas import QuestionnaireBody, SurveyTiming
from surveys.services import lifecycle
from surveys.services.templates import publish_template
from surveys.tests.test_templates import body_data
from surveys.types import SurveyConflict


class LifecycleConcurrencyTests(TransactionTestCase):
    def setUp(self) -> None:
        self.assertEqual(connection.vendor, "sqlite")
        self.assertFalse(
            connection.is_in_memory_db(),
            "These tests require the file-backed project test runner",
        )
        self.now = timezone.now()
        self.admin = CustomUser.objects.create_user(username="race-admin")
        self.org = Organization.objects.create(name="Race org", owner=self.admin)
        self.event = Event.objects.create(
            organization=self.org,
            created_by=self.admin,
            name="Race event",
            host=self.admin,
            scheduled_at=self.now,
            state=EventState.COMPLETED,
        )
        template = publish_template(
            organization_id=self.org.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(body_data()),
            audience="staff",
            timing=SurveyTiming(delay_seconds=86400),
        )
        template.enabled = template.default_selected = True
        template.save()
        self.template_id = template.pk

    def worker(self, operation: str) -> str:
        close_old_connections()
        try:
            connection.ensure_connection()
            connection.transaction_mode = "DEFERRED"
            if operation == "select":
                lifecycle.set_event_selection(
                    event_id=self.event.pk,
                    template_ids=frozenset(),
                    actor=self.admin,
                    now=self.now,
                )
            elif operation == "deliver":
                survey = EventSurvey.objects.get(event_id=self.event.pk)
                lifecycle.start_delivery(
                    survey_id=survey.pk, now=self.now + timedelta(days=1)
                )
            else:
                lifecycle.reconcile_event(event_id=self.event.pk, now=self.now)
            return "ok"
        except SurveyConflict:
            return "conflict"
        finally:
            close_old_connections()

    def test_selection_races_first_delivery(self) -> None:
        lifecycle.reconcile_event(event_id=self.event.pk, now=self.now)
        for winner in ("select", "deliver"):
            with self.subTest(winner=winner):
                EventSurveySelectionState.objects.filter(event=self.event).update(
                    delivery_started=False
                )
                EventSurvey.objects.filter(event=self.event).update(
                    selection_active=True, state="scheduled"
                )
                held = ThreadEvent()
                attempted = ThreadEvent()
                release = ThreadEvent()
                original = lifecycle._event_guard

                def guarded(event_id: int) -> EventSurveySelectionState:
                    if not held.is_set():
                        guard = original(event_id)
                        held.set()
                        if not release.wait(timeout=20):
                            raise AssertionError("race release timed out")
                        return guard
                    attempted.set()
                    return original(event_id)

                with patch.object(lifecycle, "_event_guard", side_effect=guarded):
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        first = pool.submit(self.worker, winner)
                        self.assertTrue(held.wait(timeout=20))
                        second = pool.submit(
                            self.worker, "deliver" if winner == "select" else "select"
                        )
                        self.assertTrue(attempted.wait(timeout=20))
                        release.set()
                        self.assertEqual(first.result(timeout=30), "ok")
                        self.assertEqual(second.result(timeout=30), "conflict")
                survey = EventSurvey.objects.get(event=self.event)
                self.assertEqual(survey.selection_active, winner == "deliver")

    def test_concurrent_reconciliation_materializes_once(self) -> None:
        held = ThreadEvent()
        attempted = ThreadEvent()
        original = lifecycle._event_guard

        def guarded(event_id: int) -> EventSurveySelectionState:
            if held.is_set():
                attempted.set()
                return original(event_id)
            guard = original(event_id)
            held.set()
            self.assertTrue(attempted.wait(timeout=20))
            return guard

        with patch.object(lifecycle, "_event_guard", side_effect=guarded):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.worker, "reconcile")
                self.assertTrue(held.wait(timeout=20))
                second = pool.submit(self.worker, "reconcile")
                self.assertEqual(first.result(timeout=30), "ok")
                self.assertEqual(second.result(timeout=30), "ok")
        self.assertEqual(EventSurvey.objects.filter(event=self.event).count(), 1)
        self.assertEqual(SurveyInvitation.objects.count(), 1)
