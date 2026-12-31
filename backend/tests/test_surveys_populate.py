from unittest.mock import patch
from uuid import UUID, uuid4

from django.test import TestCase, override_settings
from django.utils import timezone

from app.models import CustomUser
from events.completion import close_event
from events.constants import EventState
from events.models import Event
from org.models import Organization, OrgApiConnection
from surveys.models import (
    EventSurvey,
    SurveyDraft,
    SurveyExport,
    SurveyInvitation,
    SurveyResponse,
)
from surveys.schemas import QuestionnaireBody, SurveyTiming
from surveys.services.lifecycle import set_event_selection
from surveys.services.submissions import save_draft, submit_response
from surveys.services.templates import publish_template
from tests.data.signup_windows import SIGNUP_WINDOWS_ORG
from tests.data.surveys import ORG_PK_BASE, SCENARIOS
from tests.populate.surveys import (
    advance_survey_scenario,
    populate_surveys_data,
    reset_survey_scenario,
)


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class SurveyPopulateTests(TestCase):
    def test_fixture_orgs_use_their_reserved_pks(self) -> None:
        with (
            patch("celery.app.task.Task.apply_async"),
            patch("surveys.delivery.export.request_bytes"),
            patch("discordbot.dm.send.send_dm"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            populate_surveys_data()
        pks = set(
            Organization.objects.filter(name__startswith="Survey Fixture").values_list(
                "pk", flat=True
            )
        )
        self.assertEqual(pks, set(range(ORG_PK_BASE, ORG_PK_BASE + 2 * len(SCENARIOS))))
        self.assertNotIn(SIGNUP_WINDOWS_ORG.pk, pks)

    def test_populate_is_idempotent_and_offline(self) -> None:
        with (
            patch("celery.app.task.Task.apply_async") as publish,
            patch("surveys.delivery.export.request_bytes") as transport,
            patch("discordbot.dm.send.send_dm") as dm,
            self.captureOnCommitCallbacks(execute=True),
        ):
            populate_surveys_data()
            first = reset_survey_scenario("responses")
            populate_surveys_data()
            self.assertEqual(Event.objects.filter(pk=first["event_id"]).count(), 1)
            self.assertEqual(
                Organization.objects.filter(name=first["org_name"]).count(), 1
            )
            self.assertEqual(set(first["invitations"]), {"attendee", "helper"})
            self.assertFalse(
                CustomUser.objects.filter(
                    pk__gte=12000, pk__lt=12000 + 10 * len(SCENARIOS)
                )
                .exclude(discordId__isnull=True)
                .exclude(discordId="")
                .exists()
            )
            self.assertFalse(
                OrgApiConnection.objects.filter(
                    organization__name__startswith="Survey Fixture", enabled=True
                ).exists()
            )
        publish.assert_not_called()
        transport.assert_not_called()
        dm.assert_not_called()

    def test_reset_is_scoped_and_clears_private_history(self) -> None:
        other = reset_survey_scenario("permissions")
        first = reset_survey_scenario("responses")
        invitation = SurveyInvitation.objects.get(pk=first["invitations"]["attendee"])
        actor = invitation.user
        save_draft(
            invitation_id=invitation.pk,
            actor=actor,
            revision_id=UUID(first["revision_id"]),
            answers={first["question_id"]: "Synthetic private draft"},
            now=timezone.now(),
        )
        submit_response(
            invitation_id=invitation.pk,
            actor=actor,
            revision_id=UUID(first["revision_id"]),
            answers={first["question_id"]: "Synthetic final response"},
            confirmed=True,
            now=timezone.now(),
        )
        self.assertTrue(
            SurveyResponse.objects.filter(survey_id=first["survey_id"]).exists()
        )
        self.assertTrue(
            SurveyExport.objects.filter(response__survey_id=first["survey_id"]).exists()
        )
        helper = SurveyInvitation.objects.get(pk=first["invitations"]["helper"])
        save_draft(
            invitation_id=helper.pk,
            actor=helper.user,
            revision_id=UUID(first["revision_id"]),
            answers={first["question_id"]: "Synthetic unsubmitted draft"},
            now=timezone.now(),
        )
        self.assertTrue(SurveyDraft.objects.filter(invitation=helper).exists())
        second = reset_survey_scenario("responses")
        self.assertNotEqual(first["survey_id"], second["survey_id"])
        self.assertTrue(Event.objects.filter(pk=other["event_id"]).exists())
        self.assertTrue(EventSurvey.objects.filter(pk=other["survey_id"]).exists())
        self.assertFalse(
            SurveyDraft.objects.filter(
                invitation_id__in=[invitation.pk, helper.pk]
            ).exists()
        )
        self.assertFalse(
            SurveyResponse.objects.filter(survey_id=first["survey_id"]).exists()
        )
        self.assertFalse(
            SurveyExport.objects.filter(response__survey_id=first["survey_id"]).exists()
        )
        self.assertEqual(
            Event.objects.filter(organization_id=second["org_id"]).count(), 1
        )

    def test_staff_without_conduct_and_attendee_prerequisites(self) -> None:
        staff = reset_survey_scenario("staff")
        waiting = reset_survey_scenario("waiting")
        self.assertEqual(staff["state"], "open")
        self.assertEqual(set(staff["invitations"]), {"host", "helper"})
        self.assertEqual(waiting["state"], "waiting")
        self.assertEqual(waiting["invitations"], {})
        finalized = advance_survey_scenario("waiting", "finalize")
        self.assertEqual(finalized["state"], "open")
        self.assertEqual(set(finalized["invitations"]), {"attendee", "helper"})
        self.assertEqual(finalized["survey_id"], waiting["survey_id"])

    def test_reopen_and_recompletion_preserve_instances_and_drafts(self) -> None:
        data = reset_survey_scenario("lifecycle")
        self.assertEqual(set(data["invitations"]), {"host", "helper", "attendee"})
        self.assertEqual(
            SurveyInvitation.objects.filter(survey_id=data["survey_id"]).count(), 3
        )
        invitation = SurveyInvitation.objects.get(pk=data["invitations"]["attendee"])
        save_draft(
            invitation_id=invitation.pk,
            actor=invitation.user,
            revision_id=UUID(data["revision_id"]),
            answers={data["question_id"]: "Synthetic resumable draft"},
            now=timezone.now(),
        )
        self.assertEqual(
            advance_survey_scenario("lifecycle", "reopen")["state"], "paused"
        )
        advance_survey_scenario("lifecycle", "prepare-resume")
        event = Event.objects.nocache().get(pk=data["event_id"])
        with (
            patch("celery.app.task.Task.apply_async") as publish,
            self.captureOnCommitCallbacks(execute=True),
        ):
            close_event(
                event,
                new_state=EventState.COMPLETED,
                source="admin",
                actor=event.created_by,
            )
        publish.assert_not_called()
        resumed = advance_survey_scenario("lifecycle", "finalize")
        self.assertEqual(resumed["state"], "open")
        self.assertEqual(resumed["survey_id"], data["survey_id"])
        self.assertEqual(resumed["invitations"], data["invitations"])
        invitation.refresh_from_db()
        self.assertFalse(invitation.suppressed)
        save_draft(
            invitation_id=invitation.pk,
            actor=invitation.user,
            revision_id=UUID(data["revision_id"]),
            answers={data["question_id"]: "Synthetic resumable draft"},
            now=timezone.now(),
        )
        self.assertEqual(
            SurveyDraft.objects.get(invitation=invitation).answers,
            {data["question_id"]: "Synthetic resumable draft"},
        )

    def test_management_snapshot_follows_new_template_selection(self) -> None:
        data = reset_survey_scenario("management")
        actor = CustomUser.objects.get(pk=data["users"]["admin"])
        body = data["questionnaire"]
        body["title"] = "Synthetic newly published template"
        question_id = str(uuid4())
        body["questions"][0]["id"] = question_id
        template = publish_template(
            organization_id=data["org_id"],
            actor=actor,
            body=QuestionnaireBody.model_validate(body),
            audience="attendees",
            timing=SurveyTiming(),
        )
        template.enabled = True
        template.save()
        set_event_selection(
            event_id=data["event_id"],
            template_ids=frozenset({template.pk}),
            actor=actor,
            now=timezone.now(),
        )
        opened = advance_survey_scenario("management", "finalize")
        self.assertEqual(opened["template_id"], str(template.pk))
        self.assertEqual(opened["question_id"], question_id)
        self.assertEqual(opened["state"], "open")
        self.assertEqual(set(opened["invitations"]), {"attendee", "helper"})
        self.assertEqual(
            EventSurvey.objects.filter(event_id=data["event_id"]).count(), 2
        )
        reset = reset_survey_scenario("management")
        self.assertNotEqual(reset["event_id"], data["event_id"])
        self.assertNotEqual(reset["template_id"], str(template.pk))
        self.assertFalse(Event.objects.filter(pk=data["event_id"]).exists())
        self.assertEqual(reset["state"], "waiting")

    def test_submission_holds_export_without_publishing_or_network(self) -> None:
        data = reset_survey_scenario("blocked")
        invitation = SurveyInvitation.objects.get(pk=data["invitations"]["attendee"])
        self.assertEqual(invitation.invitation_state, "failed")
        with (
            patch("celery.app.task.Task.apply_async") as publish,
            patch("surveys.delivery.export.request_bytes") as transport,
            patch("discordbot.dm.send.send_dm") as dm,
            self.captureOnCommitCallbacks(execute=True),
        ):
            submit_response(
                invitation_id=invitation.pk,
                actor=invitation.user,
                revision_id=UUID(data["revision_id"]),
                answers={data["question_id"]: "Synthetic offline answer"},
                confirmed=True,
                now=timezone.now(),
            )
        row = SurveyExport.objects.get(response__survey_id=data["survey_id"])
        self.assertEqual(row.state, "held")
        self.assertEqual(row.last_reason, "direction_disabled")
        self.assertIsNone(row.due_at)
        publish.assert_not_called()
        transport.assert_not_called()
        dm.assert_not_called()

    def test_user_collision_cannot_overwrite_another_fixture(self) -> None:
        user = CustomUser.objects.create(pk=12000, username="not_a_survey_fixture")
        with self.assertRaisesMessage(ValueError, "survey_fixture_user_collision"):
            reset_survey_scenario("responses")
        user.refresh_from_db()
        self.assertEqual(user.username, "not_a_survey_fixture")

    @override_settings(ROOT_URLCONF="tests.urls")
    def test_layout_reset_endpoint_is_isolated_from_mobile(self) -> None:
        mobile = reset_survey_scenario("mobile")
        response = self.client.post(
            "/surveys/reset/", {"scenario": "layout"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        layout = response.json()
        self.assertNotEqual(layout["org_id"], mobile["org_id"])
        invitation = SurveyInvitation.objects.get(pk=layout["invitations"]["attendee"])
        self.assertEqual(invitation.user_id, layout["users"]["attendee"])
        self.assertTrue(
            SurveyInvitation.objects.filter(
                pk=mobile["invitations"]["attendee"]
            ).exists()
        )
        repeated = self.client.post(
            "/surveys/reset/", {"scenario": "layout"}, content_type="application/json"
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["org_id"], layout["org_id"])
        self.assertEqual(
            EventSurvey.objects.filter(organization_id=layout["org_id"]).count(), 1
        )

    def test_layout_user_collision_cannot_overwrite_another_fixture(self) -> None:
        user = CustomUser.objects.create(pk=12100, username="not_a_layout_fixture")
        with self.assertRaisesMessage(ValueError, "survey_fixture_user_collision"):
            reset_survey_scenario("layout")
        user.refresh_from_db()
        self.assertEqual(user.username, "not_a_layout_fixture")

    @override_settings(TEST=False, ROOT_URLCONF="tests.urls")
    def test_layout_reset_endpoint_is_denied_in_production(self) -> None:
        response = self.client.post(
            "/surveys/reset/", {"scenario": "layout"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            Organization.objects.filter(name="Survey Fixture layout").exists()
        )

    @override_settings(TEST=False)
    def test_production_population_is_denied(self) -> None:
        before = Organization.objects.count()
        with self.assertRaises(ValueError):
            populate_surveys_data()
        self.assertEqual(Organization.objects.count(), before)
