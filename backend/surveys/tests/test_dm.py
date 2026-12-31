from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

from django.db import connection
from django.test.utils import CaptureQueriesContext

from discordbot.dm import ledger as dm_ledger
from discordbot.dm.keys import post_event_survey_key
from discordbot.models import DiscordDM, DMKind, DMStatus
from surveys.delivery.dm import (
    authorize_survey_dm,
    finalize_survey_dm,
    plan_survey_dms,
)
from surveys.internal_schemas import SurveyDMPlan, SurveyDMReconciliation
from surveys.models import EventSurveySelectionState
from surveys.services.lifecycle import pause_event, reconcile_event
from surveys.tests.test_submissions import RespondentFixture


class SurveyDMTests(RespondentFixture):
    def setUp(self) -> None:
        super().setUp()
        self.actor.discordId = "123456789"
        self.actor.save()

    def plan(self, *, now: datetime | None = None) -> tuple[SurveyDMPlan, ...]:
        return plan_survey_dms(now=now or self.now, limit=100)

    def claim(
        self, plan: SurveyDMPlan, token: str = "central-a"
    ) -> dm_ledger.ClaimResult:
        return dm_ledger.claim(
            dm_ledger.DMClaim(
                kind=DMKind.POST_EVENT_SURVEY,
                idempotency_key=plan.idempotency_key,
                claim_token=token,
                discord_user_id=plan.discord_user_id or "",
                recipient_user_id=plan.recipient_user_id,
                organization_id=plan.organization_id,
                context={
                    "survey_id": str(plan.survey_id),
                    "purpose": plan.survey_claim.purpose,
                },
                survey_claim=plan.survey_claim,
            ),
            now=self.now,
        )

    def finalize(
        self, plan: SurveyDMPlan, *, now: datetime | None = None
    ) -> SurveyDMReconciliation:
        return finalize_survey_dm(**plan.survey_claim.model_dump(), now=now or self.now)

    def test_keys_and_deduplicated_planning(self) -> None:
        (plan,) = self.plan()
        self.assertEqual(
            plan.idempotency_key,
            f"post_event_survey:invitation:{self.invitation.pk}:invitation",
        )
        self.assertNotEqual(
            plan.idempotency_key,
            post_event_survey_key(invitation_id=self.invitation.pk, purpose="reminder"),
        )
        self.assertEqual(self.plan(), ())
        self.assertTrue(
            authorize_survey_dm(**plan.survey_claim.model_dump(), now=self.now)
        )
        self.assertEqual(plan.recipient_user_id, self.actor.pk)
        self.assertNotIn("response", plan.model_dump_json())

    def test_stale_survey_fence_rejected_at_central_mark_sending(self) -> None:
        (a,) = self.plan()
        row = self.claim(a)
        self.assertTrue(
            authorize_survey_dm(**a.survey_claim.model_dump(), now=self.now)
        )
        pause_event(event_id=self.event.pk, now=self.now)
        reconcile_event(event_id=self.event.pk, now=self.now)
        self.assertEqual(self.plan(), ())
        later = self.now + timedelta(seconds=601)
        (b,) = self.plan(now=later)
        self.assertNotEqual(a.survey_claim.fence, b.survey_claim.fence)
        self.assertFalse(
            dm_ledger.mark_sending(row.id, claim_token="central-a", now=later)
        )
        self.assertEqual(self.finalize(a).state, "stale")
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.invitation_lease_token, b.survey_claim.fence)
        self.assertIsNone(DiscordDM.objects.get().send_started_at)

    def test_expired_fence_rejected_without_replacement(self) -> None:
        (plan,) = self.plan()
        row = self.claim(plan)
        later = self.now + timedelta(minutes=3)
        self.assertFalse(
            dm_ledger.mark_sending(row.id, claim_token="central-a", now=later)
        )

    def test_claim_binding_is_mandatory_and_routing_is_checked(self) -> None:
        (plan,) = self.plan()
        req = dm_ledger.DMClaim(
            kind=DMKind.POST_EVENT_SURVEY,
            idempotency_key=plan.idempotency_key,
            claim_token="central-a",
            discord_user_id=plan.discord_user_id,
            recipient_user_id=plan.recipient_user_id,
            organization_id=plan.organization_id,
            context={"survey_id": str(plan.survey_id), "purpose": "invitation"},
            survey_claim=plan.survey_claim,
        )
        for bad in (
            replace(req, survey_claim=None),
            replace(req, idempotency_key="tampered"),
            replace(req, discord_user_id="999"),
            replace(req, recipient_user_id=self.admin.pk),
            replace(req, organization_id=self.org.pk + 1),
            replace(req, tournament_log_id=1),
            replace(req, context={"survey_id": str(uuid4()), "purpose": "invitation"}),
            replace(
                req,
                survey_claim=plan.survey_claim.model_copy(update={"fence": uuid4()}),
            ),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                dm_ledger.claim(bad, now=self.now)
        self.assertFalse(DiscordDM.objects.exists())

    def test_sent_ledger_reconciles_lost_survey_finalize(self) -> None:
        (plan,) = self.plan()
        row = self.claim(plan)
        self.assertTrue(
            dm_ledger.mark_sending(row.id, claim_token="central-a", now=self.now)
        )
        dm_ledger.finalize(
            row.id,
            dm_ledger.DMFinal(status=DMStatus.SENT),
            claim_token="central-a",
            now=self.now,
        )
        self.assertEqual(self.plan(now=self.now + timedelta(minutes=3)), ())
        self.invitation.refresh_from_db()
        self.assertEqual(self.invitation.invitation_state, "delivered")
        self.assertEqual(DiscordDM.objects.count(), 1)

    def test_abandoned_central_claim_recovers(self) -> None:
        (a,) = self.plan()
        first = self.claim(a)
        at_threshold = self.now + timedelta(seconds=600)
        self.assertEqual(
            self.finalize(a, now=self.now + timedelta(seconds=120)).state, "pending"
        )
        self.assertEqual(self.plan(now=at_threshold), ())
        (b,) = self.plan(now=at_threshold + timedelta(microseconds=1))
        self.assertEqual(a.idempotency_key, b.idempotency_key)
        second = dm_ledger.claim(
            dm_ledger.DMClaim(
                kind=DMKind.POST_EVENT_SURVEY,
                idempotency_key=b.idempotency_key,
                claim_token="central-b",
                discord_user_id=b.discord_user_id,
                recipient_user_id=b.recipient_user_id,
                organization_id=b.organization_id,
                context={"survey_id": str(b.survey_id), "purpose": "invitation"},
                survey_claim=b.survey_claim,
            ),
            now=at_threshold + timedelta(microseconds=1),
        )
        self.assertTrue(second.granted)
        self.assertEqual(first.id, second.id)
        self.assertEqual(second.attempts, 2)

    def test_authoritative_terminal_and_retry_states(self) -> None:
        (plan,) = self.plan()
        row = self.claim(plan)
        for status, error_class, expected in (
            (DMStatus.SKIPPED_TEST_MODE, None, "skipped"),
            (DMStatus.SKIPPED_NO_DISCORD, None, "skipped"),
            (DMStatus.SKIPPED_DISABLED, None, "skipped"),
            (DMStatus.FAILED, "permanent", "failed"),
            (DMStatus.FAILED, "pre_send", "retry"),
            (DMStatus.UNKNOWN, None, "uncertain"),
        ):
            with self.subTest(status=status, error_class=error_class):
                ledger = DiscordDM.objects.get(pk=row.id)
                ledger.status = status
                ledger.retryable = error_class == "pre_send"
                ledger.save()
                self.assertEqual(self.finalize(plan).state, expected)

    def test_send_started_is_uncertain_and_never_replanned(self) -> None:
        (plan,) = self.plan()
        row = self.claim(plan)
        self.assertTrue(
            dm_ledger.mark_sending(row.id, claim_token="central-a", now=self.now)
        )
        self.assertEqual(self.finalize(plan).state, "uncertain")
        self.assertEqual(self.plan(now=self.now + timedelta(hours=1)), ())

    def test_missing_ledger_retries_but_never_counts_duplicate_as_delivered(
        self,
    ) -> None:
        (plan,) = self.plan()
        self.assertEqual(self.finalize(plan).state, "retry")
        (next_plan,) = self.plan()
        self.assertEqual(next_plan.idempotency_key, plan.idempotency_key)
        self.assertNotEqual(next_plan.survey_claim.fence, plan.survey_claim.fence)

    def test_submit_pause_close_and_loss_of_eligibility_suppress_authorization(
        self,
    ) -> None:
        (plan,) = self.plan()
        self.submit()
        self.assertFalse(
            authorize_survey_dm(**plan.survey_claim.model_dump(), now=self.now)
        )
        self.assertEqual(self.plan(now=self.now + timedelta(days=3)), ())

    def test_one_reminder_only_for_non_submitters(self) -> None:
        (first,) = self.plan()
        row = self.claim(first)
        dm_ledger.finalize(
            row.id,
            dm_ledger.DMFinal(status=DMStatus.SENT),
            claim_token="central-a",
            now=self.now,
        )
        self.finalize(first)
        later = self.now + timedelta(days=3)
        (reminder,) = self.plan(now=later)
        self.assertEqual(reminder.survey_claim.purpose, "reminder")
        self.assertEqual(self.plan(now=later), ())
        self.assertNotEqual(first.idempotency_key, reminder.idempotency_key)

    def test_event_guard_is_first_write_at_mark_sending(self) -> None:
        (plan,) = self.plan()
        row = self.claim(plan)
        with CaptureQueriesContext(connection) as queries:
            self.assertTrue(
                dm_ledger.mark_sending(row.id, claim_token="central-a", now=self.now)
            )
        writes = [
            q["sql"]
            for q in queries
            if q["sql"].startswith(("UPDATE", "INSERT", "DELETE"))
        ]
        self.assertIn("surveys_eventsurveyselectionstate", writes[0])

    def test_central_send_start_sets_first_delivery_lock(self) -> None:
        (plan,) = self.plan()
        row = self.claim(plan)
        EventSurveySelectionState.objects.filter(event=self.event).update(
            delivery_started=False
        )
        self.assertTrue(
            dm_ledger.mark_sending(row.id, claim_token="central-a", now=self.now)
        )
        self.assertTrue(
            EventSurveySelectionState.objects.get(event=self.event).delivery_started
        )

    def test_changed_routing_is_rejected_at_mark_sending(self) -> None:
        (plan,) = self.plan()
        row = self.claim(plan)
        DiscordDM.objects.filter(pk=row.id).update(idempotency_key="wrong-key")
        self.assertFalse(
            dm_ledger.mark_sending(row.id, claim_token="central-a", now=self.now)
        )
