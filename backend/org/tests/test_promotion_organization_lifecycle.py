import json
from dataclasses import replace
from typing import Any

from django.conf import settings
from django.db.models import Sum
from django.test import override_settings

from app.models import CustomUser
from config.promotion_sync import PromotionSyncConfig
from org.contributions.kinds import ContributionKind
from org.integration import points
from org.integration.contacts import parse_import_batch
from org.models import ContributionEntry, ContributionPointValue, OrgLog, OrgUser
from org.models_promotion_policy import CreditMode, PromotionCreditPolicy
from org.models_promotion_sync import (
    AssociationReason,
    AssociationState,
    ExternalPromotionReceipt,
    OutboxState,
    PointStatus,
    PromotionContactOutbox,
)
from org.tests.test_integration_contacts import UNBOUND_OCCASION
from org.tests.test_promotion_ledger import _LedgerBase
from user.discord_accounts import merge_discord_accounts


class _OrganizationLifecycleBase(_LedgerBase):
    credit_mode: str = CreditMode.ORGANIZATION

    def setUp(self) -> None:
        super().setUp()
        binding = replace(
            settings.PROMOTION_SYNC.for_org(self.org.pk), credit_mode=self.credit_mode
        )
        config = override_settings(
            PROMOTION_SYNC=PromotionSyncConfig(bindings=(binding,))
        )
        config.enable()
        self.addCleanup(config.disable)
        PromotionCreditPolicy.objects.create(
            organization=self.org, credit_mode=self.credit_mode
        )
        OrgUser.objects.get_or_create(organization=self.org, user=self.promoter)
        ContributionPointValue.objects.create(
            organization=self.org, kind=ContributionKind.PROMO_MESSAGE, points=7
        )

    def contact(
        self,
        source_id: int = 8021,
        *,
        target: CustomUser | None = None,
        promoter: CustomUser | str | None = "member",
        mapped: bool = True,
        **overrides: Any,
    ) -> ExternalPromotionReceipt:
        if not mapped:
            overrides.setdefault("occasion_id", str(UNBOUND_OCCASION))
        target = target or self.recipient
        data = self.entry(
            source_id,
            target,
            promoter=self.member if promoter == "member" else promoter,
            **overrides,
        )
        parsed = parse_import_batch(self.batch([data])).entries[0]
        receipt = ExternalPromotionReceipt.objects.create(
            organization=self.org,
            source="contact_log",
            source_contact_id=source_id,
            credit_mode=CreditMode.ORGANIZATION,
            event=self.event if mapped else None,
            recorded_at=parsed.recorded_at,
            contact_date_ny=parsed.contact_date_ny,
            contact_method=parsed.contact_method,
            contact_reason=parsed.contact_reason,
            occasion_id=parsed.occasion_id,
            event_date=parsed.event_date,
            forced=parsed.forced,
            source_hash=parsed.source_hash,
            discord_id=parsed.target_discord_id,
            promoter_discord_id=parsed.promoter_discord_id or "",
            user=target,
            association_state=AssociationState.LINKED,
        )
        points.settle(receipt)
        return receipt

    def total(self, receipt: ExternalPromotionReceipt) -> int:
        return (
            ContributionEntry.objects.nocache()
            .filter(external_contact=receipt)
            .aggregate(total=Sum("points"))["total"]
            or 0
        )


class OrganizationLifecycleTests(_OrganizationLifecycleBase):
    def test_eventless_edit_freezes_identity_and_credit_ancestry(self) -> None:
        receipt = self.contact(mapped=False)
        [original] = self.credits(receipt)
        target = self.non_member_player("org_lifecycle_new_target")
        body = self.imported(
            [
                self.entry(
                    8021,
                    target,
                    promoter=self.promoter,
                    occasion_id="4242",
                    recorded_at="2026-12-01T10:00:00Z",
                    contact_date_ny="2026-12-01",
                )
            ]
        )
        self.assertEqual(body["restored_local"], 0)
        receipt.refresh_from_db()
        old, replacement = self.credits(receipt)
        self.assertTrue(old.voided)
        self.assertFalse(replacement.voided)
        self.assertEqual(replacement.org_user.user_id, self.promoter.pk)
        self.assertEqual(replacement.occurred_at.month, 12)
        [void] = self.reversals(original, ContributionKind.PROMO_VOID)
        self.assertEqual((void.points, void.occurred_at), (-7, original.occurred_at))
        self.assertEqual(self.total(receipt), 7)
        audit = OrgLog.objects.get(action="update_external_contact")
        previous = audit.details["previous"]
        self.assertEqual(previous["credit_mode"], "organization")
        self.assertEqual(previous["user_id"], self.recipient.pk)
        self.assertNotIn(self.recipient.discordId, json.dumps(audit.details))
        self.assertNotIn(self.member.discordId, json.dumps(audit.details))
        self.assertEqual(previous["live_credit_ids"], [original.pk])

    def test_eventless_ineligible_edit_retract_and_resurrect(self) -> None:
        receipt = self.contact(mapped=False)
        [original] = self.credits(receipt)
        self.imported(
            [
                self.entry(
                    8021,
                    self.recipient,
                    promoter=self.member,
                    occasion_id="4242",
                    contact_reason="GENERAL",
                )
            ]
        )
        receipt.refresh_from_db()
        self.assertEqual(receipt.point_status, PointStatus.NOT_APPLICABLE)
        self.assertEqual(self.total(receipt), 0)
        self.assertEqual(points.retract(receipt), 0)
        body = self.imported(
            [
                self.entry(
                    8021,
                    self.recipient,
                    promoter=self.member,
                    occasion_id="4242",
                    contact_reason="FOLLOW_UP",
                )
            ]
        )
        self.assertEqual(body["restored_local"], 0)
        self.assertEqual(body["reinstated"], 1)
        self.assertEqual(len([c for c in self.credits(receipt) if not c.voided]), 1)
        self.assertEqual(self.total(receipt), 7)
        self.assertEqual(
            self.reversals(original, ContributionKind.PROMO_VOID)[0].points, -7
        )

    def test_deleted_eventless_target_stays_quarantined_through_edit(self) -> None:
        target = self.non_member_player("org_lifecycle_deleted")
        discord_id = target.discordId
        receipt = self.contact(mapped=False, target=target, promoter=None)
        self.assertEqual(receipt.point_status, PointStatus.UNCREDITED)
        target.delete()
        body = self.imported(
            [self.entry(8021, discord_id, promoter=self.member, occasion_id="4242")]
        )
        receipt.refresh_from_db()
        self.assertEqual(body["results"][0]["status"], "updated")
        self.assertEqual(receipt.association_state, AssociationState.QUARANTINED)
        self.assertEqual(receipt.association_reason, AssociationReason.ACCOUNT_DELETED)
        self.assertIsNone(receipt.user_id)
        [credit] = self.credits(receipt)
        self.assertEqual(credit.org_user.user_id, self.member.pk)
        self.assertIsNone(credit.event_id)

    def test_eventless_membership_enrichment_and_late_echo_preserve_month(self) -> None:
        outsider = self.non_member_player("org_lifecycle_enrichment")
        receipt = self.contact(mapped=False, promoter=outsider)
        self.assertEqual(receipt.point_status, PointStatus.UNCREDITED)
        OrgUser.objects.create(organization=self.org, user=outsider)
        self.imported(
            [self.entry(8021, self.recipient, promoter=outsider, occasion_id="4242")]
        )
        [credit] = self.credits(receipt)
        send = self.send()
        PromotionContactOutbox.objects.filter(local_send_id=send.pk).update(
            state=OutboxState.APPLIED, applied_contact_log_id=8021
        )
        receipt.refresh_from_db()
        outcome = points.reclassify_echo(receipt)
        self.assertEqual((outcome.point, outcome.restored_local), (PointStatus.ECHO, 0))
        [void] = self.reversals(credit, ContributionKind.PROMO_VOID)
        self.assertEqual((void.points, void.occurred_at), (-7, credit.occurred_at))
        self.assertEqual(self.total(receipt), 0)
        self.assertFalse(self.entry_for(send).voided)

    def test_eventless_promoter_merge_preserves_historical_credit(self) -> None:
        receipt = self.contact(mapped=False)
        [credit] = self.credits(receipt)
        keep = self.non_member_player("org_lifecycle_keep_promoter")
        OrgUser.objects.create(organization=self.org, user=keep)
        merge_discord_accounts(keep=keep, drop=self.member)
        credit.refresh_from_db()
        self.assertEqual(credit.org_user.user_id, keep.pk)
        self.assertFalse(credit.voided)
        self.assertEqual(points.retract(receipt), 0)
        [void] = self.reversals(credit, ContributionKind.PROMO_VOID)
        self.assertEqual(void.org_user_id, credit.org_user_id)
        self.assertEqual(self.total(receipt), 0)

    def test_mapped_target_edit_restores_frozen_alias_once(self) -> None:
        send = self.send()
        receipt = self.contact()
        local = self.entry_for(send)
        self.assertTrue(local.voided)
        other = self.non_member_player("org_lifecycle_alias")
        body = self.imported([self.entry(8021, other, promoter=self.member)])
        self.assertEqual(body["restored_local"], 1)
        local.refresh_from_db()
        self.assertFalse(local.voided)
        self.assertEqual(self.total(receipt), 7)
        self.assertTrue(points.external_point_held(self.event, other))
        body = self.imported([self.entry(8021, other, promoter=self.member)])
        self.assertEqual(body["restored_local"], 0)
        self.assertEqual(self.total(receipt), 7)
