from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from threading import Event as ThreadEvent
from typing import TypeVar
from unittest.mock import patch

from django.db import close_old_connections, connection
from django.test import TransactionTestCase

from discordbot.dm import ledger as dm_ledger
from discordbot.models import DiscordDM, DMKind
from surveys.delivery import dm as delivery
from surveys.internal_schemas import SurveyDMPlan
from surveys.models import EventSurvey, SurveyInvitation
from surveys.services import lifecycle, submissions
from surveys.tests.test_submissions import RespondentFixture

Result = TypeVar("Result")


class SurveyDMConcurrencyTests(TransactionTestCase):
    setUp = RespondentFixture.setUp

    def independent(self, operation: Callable[[], Result]) -> Result:
        close_old_connections()
        try:
            connection.ensure_connection()
            connection.transaction_mode = "DEFERRED"
            return operation()
        finally:
            close_old_connections()

    def plan(self) -> tuple[SurveyDMPlan, ...]:
        return delivery.plan_survey_dms(now=self.now, limit=100)

    def claim(self, plan: SurveyDMPlan) -> dm_ledger.ClaimResult:
        return dm_ledger.claim(
            dm_ledger.DMClaim(
                kind=DMKind.POST_EVENT_SURVEY,
                idempotency_key=plan.idempotency_key,
                claim_token="central-a",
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

    def test_independent_sqlite_planners_claim_only_one_fence(self) -> None:
        self.assertEqual(connection.vendor, "sqlite")
        self.assertFalse(connection.is_in_memory_db())
        barrier = Barrier(2)

        def plan() -> tuple[SurveyDMPlan, ...]:
            barrier.wait(timeout=20)
            return self.plan()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.independent, plan)
            second = pool.submit(self.independent, plan)
            plans = first.result(timeout=30) + second.result(timeout=30)
        self.assertEqual(len(plans), 1)
        self.assertEqual(
            SurveyInvitation.objects.get().invitation_lease_token,
            plans[0].survey_claim.fence,
        )

    def test_pause_or_submit_commits_before_stalled_send_guard(self) -> None:
        self.assertEqual(connection.vendor, "sqlite")
        self.assertFalse(connection.is_in_memory_db())
        for winner in ("pause", "submit"):
            with self.subTest(winner=winner):
                lifecycle.reconcile_event(event_id=self.event.pk, now=self.now)
                DiscordDM.objects.update(status="failed", retryable=True)
                EventSurvey.objects.filter(pk=self.survey.pk).update(state="open")
                SurveyInvitation.objects.filter(pk=self.invitation.pk).update(
                    invitation_state="pending",
                    invitation_lease_token=None,
                    invitation_lease_until=None,
                )
                (plan,) = self.plan()
                claim = self.claim(plan)
                reached = ThreadEvent()
                release = ThreadEvent()
                original = delivery._event_guard

                def guard(event_id: int) -> object:
                    reached.set()
                    self.assertTrue(release.wait(timeout=20))
                    return original(event_id)

                def win() -> None:
                    if winner == "pause":
                        lifecycle.pause_event(event_id=self.event.pk, now=self.now)
                    else:
                        submissions.submit_response(
                            invitation_id=self.invitation.pk,
                            actor=self.actor,
                            revision_id=self.revision.pk,
                            answers=self.answers,
                            confirmed=True,
                            now=self.now,
                        )

                with (
                    patch.object(delivery, "_event_guard", side_effect=guard),
                    ThreadPoolExecutor(max_workers=2) as pool,
                ):
                    send = pool.submit(
                        self.independent,
                        lambda: dm_ledger.mark_sending(
                            claim.id, claim_token="central-a", now=self.now
                        ),
                    )
                    self.assertTrue(reached.wait(timeout=20))
                    pool.submit(self.independent, win).result(timeout=30)
                    release.set()
                    self.assertFalse(send.result(timeout=30))
                self.assertIsNone(DiscordDM.objects.get(pk=claim.id).send_started_at)

    def test_send_guard_commits_before_pause_and_late_finalize_is_only_evidence(
        self,
    ) -> None:
        (plan,) = self.plan()
        claim = self.claim(plan)
        held = ThreadEvent()
        release = ThreadEvent()
        attempted = ThreadEvent()
        original = delivery._event_guard

        def guard(event_id: int) -> object:
            result = original(event_id)
            held.set()
            self.assertTrue(release.wait(timeout=20))
            return result

        def pause() -> None:
            attempted.set()
            lifecycle.pause_event(event_id=self.event.pk, now=self.now)

        with (
            patch.object(delivery, "_event_guard", side_effect=guard),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            send = pool.submit(
                self.independent,
                lambda: dm_ledger.mark_sending(
                    claim.id, claim_token="central-a", now=self.now
                ),
            )
            self.assertTrue(held.wait(timeout=20))
            paused = pool.submit(self.independent, pause)
            self.assertTrue(attempted.wait(timeout=20))
            release.set()
            self.assertTrue(send.result(timeout=30))
            paused.result(timeout=30)
        self.assertIsNotNone(DiscordDM.objects.get(pk=claim.id).send_started_at)
        self.assertEqual(EventSurvey.objects.get(pk=self.survey.pk).state, "paused")
        self.assertEqual(
            delivery.finalize_survey_dm(
                **plan.survey_claim.model_dump(), now=self.now
            ).state,
            "stale",
        )
