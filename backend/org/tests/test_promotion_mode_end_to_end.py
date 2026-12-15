from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import patch

from app.models import CustomUser
from events.constants import EventState
from org.contributions.kinds import ContributionKind
from org.contributions.queries import org_total
from org.contributions.services import award_entry, set_point_value
from org.integration.policy_reconciliation import (
    ReconciliationError,
    apply_credit_mode_change,
    plan_credit_mode_change,
)
from org.models import (
    ContributionEntry,
    OrgApiPromotionAdoption,
    OrgApiPromotionBinding,
    OrgApiPromotionEventBinding,
    OrgLog,
    OrgUser,
)
from org.models_promotion import PromoSend
from org.models_promotion_policy import PromotionCreditPolicy
from org.models_promotion_sync import (
    ExternalPromotionReceipt,
    OutboxState,
    PromotionContactOutbox,
)
from org.standing.periods import parse_period
from org.tests.test_integration_contacts import (
    COMPLETED_OCCASION,
    GUILD,
    GUILD_ONLY_ID,
    OCCASION,
    age_import,
)
from org.tests.test_promotion_organization_lifecycle import _OrganizationLifecycleBase

OCCURRED = datetime(2026, 11, 15, 12, tzinfo=UTC)
# Local sends land in a different month from the imported contacts.
SENT = datetime(2026, 12, 15, 12, tzinfo=UTC)
ENRICHED_PROMOTER = "990000000000000077"


class PromotionModeEndToEndTests(_OrganizationLifecycleBase):
    def ledger(self, org_id: int) -> list[dict[str, Any]]:
        return list(
            ContributionEntry.objects.nocache()
            .filter(organization_id=org_id)
            .order_by("pk")
            .values()
        )

    def accounting_state(self) -> tuple[list[dict[str, Any]], ...]:
        return (
            self.ledger(self.org.pk),
            list(ExternalPromotionReceipt.objects.order_by("pk").values()),
            list(PromotionCreditPolicy.objects.order_by("pk").values()),
            list(OrgApiPromotionBinding.objects.order_by("pk").values()),
            list(OrgLog.objects.order_by("pk").values()),
        )

    def live_ids(self, source_id: int) -> list[int]:
        return [c.pk for c in self.credits(self.receipt(source_id)) if not c.voided]

    def test_policy_roundtrip_never_duplicates_retained_or_reversed_evidence(
        self,
    ) -> None:
        binding = OrgApiPromotionBinding.objects.create(
            organization=self.org,
            connection=self.issued.token.connection,
            guild_id=GUILD,
            credit_mode="organization",
        )
        OrgApiPromotionAdoption.objects.create(
            organization=self.org, connection=binding.connection, adopted_by=self.admin
        )
        for event, occasion in (
            (self.event, OCCASION),
            (self.completed_event, COMPLETED_OCCASION),
        ):
            OrgApiPromotionEventBinding.objects.create(
                binding=binding, event=event, occasion_id=occasion
            )
        control_member = OrgUser.objects.create(
            organization=self.other_org, user=self.member
        )
        award_entry(
            org=self.other_org,
            user=control_member.user,
            kind=ContributionKind.PROMO_MESSAGE,
            occurred_at=OCCURRED,
            event=self.other_event,
        )
        control_before = self.ledger(self.other_org.pk)
        control_logs = list(OrgLog.objects.filter(organization=self.other_org).values())
        self.completed_event.state = EventState.UPCOMING
        self.completed_event.save(update_fields=["state"])
        with patch.object(
            PromoSend._meta.get_field("sent_at"), "_get_default", lambda: SENT
        ):
            displaced_send = self.send()
            echo_send = self.send(self.member, event=self.completed_event)
        self.assertEqual(echo_send.sent_at, SENT)
        local_month = parse_period(self.org, "2026-12")
        displaced = self.entry_for(displaced_send)
        echo_credit = self.entry_for(echo_send)
        PromotionContactOutbox.objects.filter(local_send_id=echo_send.pk).update(
            state=OutboxState.APPLIED, applied_contact_log_id=4
        )
        rows = [
            self.entry(1, self.recipient, promoter=self.member),
            self.entry(2, self.recipient, promoter=self.member),
            self.entry(
                3,
                GUILD_ONLY_ID,
                promoter=self.member,
                occasion_id="4242",
                contact_reason="FOLLOW_UP",
            ),
            self.entry(
                4, self.member, promoter=self.promoter, event=self.completed_event
            ),
            self.entry(
                5, self.recipient, promoter=self.member, contact_reason="GENERAL"
            ),
            self.entry(
                6,
                self.recipient,
                promoter=ENRICHED_PROMOTER,
                event=self.completed_event,
            ),
        ]
        for row in rows:
            row.update(recorded_at="2026-11-15T12:00:00Z", contact_date_ny="2026-11-15")
        result = self.imported(rows)
        self.assertEqual(
            [r["point"] for r in result["results"]],
            [
                "credited",
                "duplicate",
                "credited",
                "echo",
                "not_applicable",
                "uncredited",
            ],
        )
        displaced.refresh_from_db()
        self.assertTrue(displaced.voided)
        original = {source: self.live_ids(source) for source in (1, 3)}
        before_replay = self.ledger(self.org.pk)
        self.assertEqual(self.imported(rows)["unchanged"], 6)
        self.assertEqual(self.ledger(self.org.pk), before_replay)

        enriched = CustomUser.objects.create_user(
            username="lifecycle_enriched_promoter",
            password="x",
            discordId=ENRICHED_PROMOTER,
        )
        OrgUser.objects.create(organization=self.org, user=enriched)
        self.imported([rows[-1]])
        [enriched_credit] = self.credits(self.receipt(6))
        self.assertEqual(enriched_credit.org_user.user_id, enriched.pk)
        self.assertIsNone(enriched_credit.event_id)
        original[6] = [enriched_credit.pk]

        self.event.delete()
        for source, ids in original.items():
            self.assertEqual(self.live_ids(source), ids)
        self.assertEqual(len(self.live_ids(2)), 1)
        self.assertEqual(self.live_ids(4), [])
        self.assertEqual(self.live_ids(5), [])
        for source in (1, 2, 3):
            self.assertIsNone(self.receipt(source).event_id)
        before_replay = self.ledger(self.org.pk)
        self.imported(rows)
        self.assertEqual(self.ledger(self.org.pk), before_replay)
        self.assertEqual(org_total(self.org, parse_period(self.org, "2026-11")), 28)

        modes = {
            "expected_mode": "organization",
            "expected_revision": 1,
            "desired_mode": "event",
        }
        before_preview = self.accounting_state()
        stale = plan_credit_mode_change(self.org, **modes)
        self.assertEqual(self.accounting_state(), before_preview)
        self.imported(rows)
        before_stale_apply = self.accounting_state()
        with self.assertRaisesMessage(ReconciliationError, "stale_plan"):
            apply_credit_mode_change(
                self.org.pk,
                expected_digest=stale.digest,
                operator="lifecycle-operator",
                **modes,
            )
        self.assertEqual(self.accounting_state(), before_stale_apply)

        plan = plan_credit_mode_change(self.org, **modes)
        self.assertEqual((plan.counts["voids"], plan.counts["new_awards"]), (4, 1))
        old_credits = [
            credit
            for source in (1, 2, 3, 6)
            for credit in self.credits(self.receipt(source))
            if not credit.voided
        ]
        apply_credit_mode_change(
            self.org.pk,
            expected_digest=plan.digest,
            operator="lifecycle-operator",
            **modes,
        )
        for old in old_credits:
            old.refresh_from_db()
            self.assertTrue(old.voided)
            [reversal] = self.reversals(old, ContributionKind.PROMO_VOID)
            self.assertEqual(
                (reversal.points, reversal.occurred_at, reversal.org_user_id),
                (-7, old.occurred_at, old.org_user_id),
            )
        for source in (1, 2, 3, 4, 5):
            self.assertEqual(self.live_ids(source), [])
        [replacement_id] = self.live_ids(6)
        self.assertNotEqual(replacement_id, enriched_credit.pk)
        replacement = ContributionEntry.objects.nocache().get(pk=replacement_id)
        self.assertEqual(replacement.event_id, self.completed_event.pk)
        policy = PromotionCreditPolicy.objects.get(organization=self.org)
        binding.refresh_from_db()
        self.assertEqual(
            (policy.credit_mode, policy.revision, binding.credit_mode),
            ("event", 2, "event"),
        )
        audit = OrgLog.objects.get(action="reconcile_promotion_credit_mode")
        self.assertEqual(
            (audit.details["old_revision"], audit.details["new_revision"]), (1, 2)
        )
        before_replay = self.ledger(self.org.pk)
        self.imported(rows)
        self.assertEqual(self.ledger(self.org.pk), before_replay)
        self.assertEqual(org_total(self.org, parse_period(self.org, "2026-11")), 7)

        age_import(self.receipt(6).pk)
        self.imported([], after=5, through=6)
        self.assertEqual(self.receipt(6).point_status, "retracted")
        self.assertEqual(self.live_ids(6), [])
        before_retract_replay = self.ledger(self.org.pk)
        self.imported([], after=5, through=6)
        self.assertEqual(self.ledger(self.org.pk), before_retract_replay)
        [retraction] = self.reversals(replacement, ContributionKind.PROMO_VOID)
        self.assertEqual((retraction.points, retraction.occurred_at), (-7, OCCURRED))
        set_point_value(
            self.org,
            ContributionKind.PROMO_MESSAGE,
            11,
            actor=self.admin,
            apply_to_past=True,
            since=date(2026, 11, 1),
        )
        for old in [*old_credits, replacement]:
            old.refresh_from_db()
            [reversal] = self.reversals(old, ContributionKind.PROMO_VOID)
            self.assertEqual(
                (old.points, reversal.points, reversal.occurred_at),
                (11, -11, old.occurred_at),
            )
        echo_credit.refresh_from_db()
        self.assertFalse(echo_credit.voided)
        self.assertEqual(echo_credit.points, 11)
        live = ContributionEntry.objects.nocache().filter(
            organization=self.org, kind="promo_message", voided=False
        )
        self.assertEqual(list(live.values_list("pk", flat=True)), [echo_credit.pk])
        self.assertEqual(org_total(self.org, parse_period(self.org, "2026-11")), 0)
        self.assertEqual(org_total(self.org, local_month), 11)
        self.assertEqual(
            org_total(self.org, parse_period(self.org, "all")),
            sum(live.values_list("points", flat=True)),
        )
        self.assertEqual(self.ledger(self.other_org.pk), control_before)
        self.assertEqual(
            list(OrgLog.objects.filter(organization=self.other_org).values()),
            control_logs,
        )
