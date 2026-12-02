from uuid import uuid4

from django.contrib.admin.sites import AdminSite
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from app.admin import CustomUserAdmin
from app.models import CustomUser
from events.signups.ledger import SignupActor
from org.models import OrgUser
from org.profile_merge import merge_profiles
from surveys.models import SurveyDraft, SurveyExport, SurveyInvitation, SurveyResponse
from surveys.services.identity import (
    forget_invitation_identity,
    merge_invitation_identity,
)
from surveys.tests.test_submissions import RespondentFixture
from user.discord_accounts import merge_discord_accounts
from user.models import ProfileClaimRequest


class IdentityTests(RespondentFixture):
    def setUp(self) -> None:
        super().setUp()
        self.keep = CustomUser.objects.create_user(username="survey-kept")
        self.event.helpers.add(self.keep)
        self.kept_invitation = SurveyInvitation.objects.create(
            survey=self.survey, user=self.keep
        )

    def test_no_survey_identity_cleanup_has_no_writes(self) -> None:
        outsider = CustomUser.objects.create_user(username="survey-outsider")
        with CaptureQueriesContext(connection) as queries:
            forget_invitation_identity(user_id=outsider.pk)
        sql = [query["sql"] for query in queries if "surveys_" in query["sql"]]
        self.assertEqual(len(sql), 1, sql)
        self.assertTrue(sql[0].startswith("SELECT 1 AS"), sql)

    def test_merge_logical_or_and_fences_messages(self) -> None:
        self.submit()
        SurveyInvitation.objects.filter(pk=self.invitation.pk).update(
            invitation_lease_token=uuid4()
        )
        self.draft(invitation_id=self.kept_invitation.pk, actor=self.keep)
        merge_invitation_identity(drop_user_id=self.actor.pk, keep_user_id=self.keep.pk)
        invitation = SurveyInvitation.objects.get(user=self.keep)
        self.assertTrue(invitation.submitted)
        self.assertGreater(invitation.invitation_fence, 0)
        self.assertIsNone(invitation.invitation_lease_token)
        self.assertFalse(SurveyDraft.objects.exists())
        self.assertEqual(SurveyResponse.objects.count(), 1)
        self.assertEqual(
            self.submit(invitation_id=invitation.pk, actor=self.keep).status,
            "already_submitted",
        )

    def test_merge_preserves_unsuppressed_eligible_invitation(self) -> None:
        SurveyInvitation.objects.filter(pk=self.invitation.pk).update(suppressed=True)
        merge_invitation_identity(drop_user_id=self.actor.pk, keep_user_id=self.keep.pk)
        self.assertEqual(
            self.submit(invitation_id=self.kept_invitation.pk, actor=self.keep).status,
            "submitted",
        )

    def test_two_prior_answers_survive_no_third_allowed(self) -> None:
        self.submit()
        self.submit(invitation_id=self.kept_invitation.pk, actor=self.keep)
        merge_discord_accounts(self.keep, self.actor)
        self.assertEqual(SurveyResponse.objects.count(), 2)
        invitation = SurveyInvitation.objects.get(user=self.keep)
        self.assertEqual(
            self.submit(invitation_id=invitation.pk, actor=self.keep).status,
            "already_submitted",
        )
        self.assertEqual(SurveyResponse.objects.count(), 2)

    def test_safe_draft_transfer_and_conflicting_drafts_discarded(self) -> None:
        self.draft()
        merge_invitation_identity(drop_user_id=self.actor.pk, keep_user_id=self.keep.pk)
        self.assertEqual(SurveyDraft.objects.get().answers, self.answers)
        drop = CustomUser.objects.create_user(username="survey-other-drop")
        invitation = SurveyInvitation.objects.create(survey=self.survey, user=drop)
        SurveyDraft.objects.create(
            invitation=invitation,
            revision=self.revision,
            answers={next(iter(self.answers)): "Different"},
        )
        merge_invitation_identity(drop_user_id=drop.pk, keep_user_id=self.keep.pk)
        self.assertFalse(SurveyDraft.objects.exists())

    def test_member_claim_uses_survey_merge(self) -> None:
        self.submit()
        merge_profiles(self.keep, self.actor, actor=SignupActor.system())
        self.assertTrue(SurveyInvitation.objects.get(user=self.keep).submitted)
        self.assertEqual(SurveyResponse.objects.count(), 1)

    def test_actual_claim_approval_retains_submission_barrier(self) -> None:
        self.submit()
        self.admin.is_staff = self.admin.is_superuser = True
        self.admin.save()
        OrgUser.objects.create(organization=self.org, user=self.actor)
        OrgUser.objects.create(organization=self.org, user=self.keep)
        claim = ProfileClaimRequest.objects.create(
            claimer=self.keep,
            target_user=self.actor,
            organization=self.org,
            status=ProfileClaimRequest.Status.PENDING,
        )
        client = APIClient()
        client.force_authenticate(self.admin)
        self.assertEqual(
            client.post(f"/api/claim-requests/{claim.pk}/approve/").status_code, 200
        )
        invitation = SurveyInvitation.objects.get(user=self.keep, survey=self.survey)
        self.assertTrue(invitation.submitted)
        self.assertEqual(
            self.submit(invitation_id=invitation.pk, actor=self.keep).status,
            "already_submitted",
        )
        self.assertEqual(SurveyResponse.objects.count(), 1)

    def test_forget_removes_private_work_keeps_answers(self) -> None:
        self.submit()
        forget_invitation_identity(user_id=self.actor.pk)
        self.assertFalse(SurveyInvitation.objects.filter(user=self.actor).exists())
        self.assertEqual(SurveyResponse.objects.count(), 1)

    def test_rest_and_admin_deletion_preserve_answers(self) -> None:
        self.bind_export()
        self.submit()
        self.admin.is_staff = self.admin.is_superuser = True
        self.admin.save()
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.delete(f"/api/users/{self.actor.pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(SurveyResponse.objects.count(), 1)
        self.assertFalse(
            SurveyInvitation.objects.filter(user_id=self.actor.pk).exists()
        )
        self.submit(invitation_id=self.kept_invitation.pk, actor=self.keep)
        request = RequestFactory().post("/admin/app/customuser/")
        request.user = self.admin
        CustomUserAdmin(CustomUser, AdminSite()).delete_model(request, self.keep)
        self.assertEqual(SurveyResponse.objects.count(), 2)
        self.assertEqual(SurveyExport.objects.count(), 2)
        self.assertFalse(SurveyDraft.objects.exists())
        third = CustomUser.objects.create_user(username="survey-admin-bulk")
        self.event.helpers.add(third)
        invitation = SurveyInvitation.objects.create(survey=self.survey, user=third)
        self.draft(invitation_id=invitation.pk, actor=third)
        CustomUserAdmin(CustomUser, AdminSite()).delete_queryset(
            request, CustomUser.objects.filter(pk=third.pk)
        )
        self.assertFalse(SurveyInvitation.objects.filter(user_id=third.pk).exists())
        self.assertFalse(SurveyDraft.objects.exists())
        self.assertEqual(SurveyResponse.objects.count(), 2)
        self.assertEqual(SurveyExport.objects.count(), 2)
