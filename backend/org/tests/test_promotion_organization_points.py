from datetime import date, datetime, timezone
from typing import Any

from events.models import Event
from org.contributions.kinds import ContributionKind
from org.integration import points
from org.integration.contacts import ImportEntry
from org.models import ContributionEntry, ContributionPointValue, OrgUser
from org.models_promotion_policy import CreditMode, PromotionCreditPolicy
from org.models_promotion_sync import (
    ContactReason,
    ExternalPromotionReceipt,
    OutboxState,
    PointReason,
    PointStatus,
    PromotionContactOutbox,
    ReceiptSource,
)
from org.tests.test_promotion_ledger import _LedgerBase


class OrganizationPointsTests(_LedgerBase):
    def setUp(self) -> None:
        super().setUp()
        PromotionCreditPolicy.objects.create(
            organization=self.org, credit_mode=CreditMode.ORGANIZATION
        )
        ContributionPointValue.objects.create(
            organization=self.org, kind=ContributionKind.PROMO_MESSAGE, points=7
        )

    def contact(
        self,
        source_id: int = 8021,
        *,
        event: Event | None = None,
        reason: str = ContactReason.EVENT_INVITE,
        **overrides: Any,
    ) -> ExternalPromotionReceipt:
        fields: dict[str, Any] = {
            "organization": self.org,
            "source": ReceiptSource.CONTACT_LOG,
            "source_contact_id": source_id,
            "credit_mode": CreditMode.ORGANIZATION,
            "recorded_at": datetime(2026, 10, 31, 23, 30, tzinfo=timezone.utc),
            "contact_date_ny": date(2026, 10, 31),
            "contact_method": "DISCORD_DM",
            "contact_reason": reason,
            "source_hash": "a" * 64,
            "discord_id": self.recipient.discordId,
            "promoter_discord_id": self.member.discordId,
            "event": event,
            "occasion_id": 88 if event else None,
        }
        fields.update(overrides)
        return ExternalPromotionReceipt.objects.create(**fields)

    def test_org_invite_and_followup_credit_promoter_without_event(self) -> None:
        for source_id, reason in ((8021, "EVENT_INVITE"), (8022, "FOLLOW_UP")):
            with self.subTest(reason=reason):
                receipt = self.contact(source_id, reason=reason)
                self.assertEqual(points.settle(receipt).point, PointStatus.CREDITED)
                [credit] = self.credits(receipt)
                self.assertEqual(credit.points, 7)
                self.assertIsNone(credit.event_id)
                self.assertEqual(credit.event_name, "")
                self.assertEqual(credit.occurred_at, receipt.recorded_at)
                self.assertEqual(credit.org_user.user_id, self.member.pk)
                self.assertTrue(receipt.holds_point)

    def test_general_is_not_applicable(self) -> None:
        receipt = self.contact(reason=ContactReason.GENERAL)
        self.assertEqual(points.settle(receipt).point, PointStatus.NOT_APPLICABLE)
        self.assertFalse(receipt.holds_point)
        self.assertEqual(self.credits(receipt), [])

    def test_distinct_unbound_records_credit_independently(self) -> None:
        for source_id in (8021, 8022, 8023):
            receipt = self.contact(source_id)
            self.assertEqual(points.settle(receipt).point, PointStatus.CREDITED)
        self.assertEqual(
            ContributionEntry.objects.filter(voided=False, points=7).count(), 3
        )

    def test_uncredited_reasons_preserved_without_event(self) -> None:
        outsider = self.non_member_player("org_credit_outsider")
        cases = (
            ("", PointReason.PROMOTER_UNRESOLVED),
            ("990000000000000099", PointReason.PROMOTER_UNMATCHED),
            (outsider.discordId, PointReason.PROMOTER_NOT_MEMBER),
            (self.recipient.discordId, PointReason.SELF_CONTACT),
        )
        for source_id, (promoter, reason) in enumerate(cases, 8021):
            with self.subTest(reason=reason):
                receipt = self.contact(source_id, promoter_discord_id=promoter)
                self.assertEqual(points.settle(receipt).point, PointStatus.UNCREDITED)
                self.assertEqual(receipt.point_reason, reason)
                self.assertTrue(receipt.holds_point)
                self.assertEqual(self.credits(receipt), [])

    def test_uncredited_contact_can_settle_after_membership_resolution(self) -> None:
        outsider = self.non_member_player("org_credit_later_member")
        receipt = self.contact(promoter_discord_id=outsider.discordId)
        self.assertEqual(points.settle(receipt).point, PointStatus.UNCREDITED)
        OrgUser.objects.create(user=outsider, organization=self.org)
        self.assertEqual(points.settle(receipt).point, PointStatus.CREDITED)
        [credit] = self.credits(receipt)
        self.assertEqual(credit.org_user.user_id, outsider.pk)

    def test_mapped_invite_guard_spans_modes_and_local_send(self) -> None:
        send = self.send()
        local = self.entry_for(send)
        holder = self.contact(100, event=self.event)
        self.assertTrue(points.settle(holder).voided_local)
        [credit] = self.credits(holder)
        self.assertIsNone(credit.event_id)
        duplicate = self.contact(9, event=self.event, credit_mode=CreditMode.EVENT)
        self.assertEqual(points.settle(duplicate).point, PointStatus.DUPLICATE)
        holder.refresh_from_db()
        self.assertEqual(holder.point_status, PointStatus.CREDITED)
        self.assertTrue(points.external_point_held(self.event, self.recipient))
        self.assertEqual(points.retract(holder), 0)
        duplicate.refresh_from_db()
        self.assertEqual(duplicate.point_status, PointStatus.CREDITED)
        [event_credit] = self.credits(duplicate)
        self.assertEqual(event_credit.event_id, self.event.pk)
        self.assertEqual(points.retract(duplicate), 1)
        send.refresh_from_db()
        local.refresh_from_db()
        self.assertTrue(send.earns_points)
        self.assertFalse(local.voided)

    def test_release_chooses_lowest_numeric_candidate_and_uncredited_reserves(
        self,
    ) -> None:
        holder = self.contact(100, event=self.event, promoter_discord_id="")
        self.assertEqual(points.settle(holder).point, PointStatus.UNCREDITED)
        for source_id in (10, 2):
            receipt = self.contact(source_id, event=self.event)
            self.assertEqual(points.settle(receipt).point, PointStatus.DUPLICATE)
        points.retract(holder)
        self.assertEqual(self.receipt(2).point_status, PointStatus.CREDITED)
        self.assertEqual(self.receipt(10).point_status, PointStatus.DUPLICATE)

    def test_org_followup_does_not_claim_invitation_guard(self) -> None:
        followup = self.contact(event=self.event, reason=ContactReason.FOLLOW_UP)
        outcome = points.settle(followup)
        self.assertEqual(outcome.point, PointStatus.CREDITED)
        self.assertFalse(points.external_point_held(self.event, self.recipient))
        send = self.send()
        self.assertTrue(send.earns_points)
        invitation = self.contact(8022, event=self.event)
        self.assertTrue(points.settle(invitation).voided_local)
        self.assertEqual(points.retract(followup), 0)
        invitation.refresh_from_db()
        self.assertTrue(invitation.holds_point)
        self.assertEqual(points.retract(invitation), 1)
        send.refresh_from_db()
        self.assertTrue(send.earns_points)

    def test_followup_does_not_displace_existing_local_send(self) -> None:
        send = self.send()
        receipt = self.contact(event=self.event, reason=ContactReason.FOLLOW_UP)
        outcome = points.settle(receipt)
        self.assertEqual(outcome.point, PointStatus.CREDITED)
        self.assertFalse(outcome.voided_local)
        send.refresh_from_db()
        self.assertTrue(send.earns_points)
        self.assertFalse(self.entry_for(send).voided)

    def test_echo_suppression_precedes_award_without_event(self) -> None:
        send = self.send()
        PromotionContactOutbox.objects.filter(local_send_id=send.pk).update(
            state=OutboxState.APPLIED, applied_contact_log_id=8021
        )
        receipt = self.contact()
        self.assertEqual(points.settle(receipt).point, PointStatus.ECHO)
        self.assertEqual(receipt.origin_send_id, send.pk)
        self.assertFalse(receipt.holds_point)
        self.assertEqual(self.credits(receipt), [])
        self.assertFalse(self.entry_for(send).voided)

    def test_late_echo_voids_eventless_credit_without_local_churn(self) -> None:
        send = self.send()
        receipt = self.contact()
        points.settle(receipt)
        [credit] = self.credits(receipt)
        PromotionContactOutbox.objects.filter(local_send_id=send.pk).update(
            state=OutboxState.APPLIED, applied_contact_log_id=8021
        )
        outcome = points.reclassify_echo(receipt)
        self.assertEqual(outcome.point, PointStatus.ECHO)
        self.assertEqual(outcome.restored_local, 0)
        credit.refresh_from_db()
        self.assertTrue(credit.voided)
        self.assertFalse(self.entry_for(send).voided)
        [void] = self.reversals(credit, ContributionKind.PROMO_VOID)
        self.assertEqual(void.points, -7)
        self.assertEqual(void.occurred_at, credit.occurred_at)

    def test_replay_uses_one_live_entry(self) -> None:
        receipt = self.contact(event=self.event)
        points.settle(receipt)
        [original] = self.credits(receipt)
        points.settle(receipt)
        receipt.point_status = PointStatus.NOT_APPLICABLE
        receipt.holds_point = False
        receipt.save(update_fields=["point_status", "holds_point"])
        self.assertEqual(points.settle(receipt).point, PointStatus.CREDITED)
        self.assertEqual([entry.pk for entry in self.credits(receipt)], [original.pk])

    def test_retraction_and_reinstatement_keep_one_live_credit_and_month(self) -> None:
        receipt = self.contact()
        points.settle(receipt)
        [original] = self.credits(receipt)
        self.assertEqual(points.retract(receipt), 0)
        [void] = self.reversals(original, ContributionKind.PROMO_VOID)
        self.assertEqual((void.points, void.occurred_at), (-7, original.occurred_at))
        receipt.retracted_at = None
        receipt.point_status = PointStatus.NOT_APPLICABLE
        receipt.save(update_fields=["retracted_at", "point_status"])
        self.assertEqual(points.settle(receipt).point, PointStatus.CREDITED)
        credits = self.credits(receipt)
        self.assertEqual(len(credits), 2)
        self.assertEqual([entry.voided for entry in credits], [True, False])
        self.assertEqual(
            sum(entry.points for entry in ContributionEntry.objects.all()), 7
        )

    def revision(
        self, receipt: ExternalPromotionReceipt, **overrides: Any
    ) -> ImportEntry:
        fields: dict[str, Any] = {
            "source_contact_id": receipt.source_contact_id,
            "target_discord_id": receipt.discord_id,
            "promoter_discord_id": receipt.promoter_discord_id,
            "recorded_at": receipt.recorded_at,
            "contact_date_ny": receipt.contact_date_ny,
            "contact_method": receipt.contact_method,
            "contact_reason": receipt.contact_reason,
            "occasion_id": receipt.occasion_id,
            "event_date": None,
            "forced": False,
            "source_hash": "b" * 64,
        }
        fields.update(overrides)
        return ImportEntry(**fields)

    def test_invite_to_followup_releases_guard_and_recredits_once(self) -> None:
        send = self.send()
        receipt = self.contact(event=self.event)
        self.assertTrue(points.settle(receipt).voided_local)
        outcome = points.supersede(
            receipt, self.revision(receipt, contact_reason="FOLLOW_UP"), self.event
        )
        self.assertEqual(outcome.point, PointStatus.CREDITED)
        self.assertFalse(outcome.voided_local)
        self.assertEqual(outcome.restored_local, 1)
        old, new = self.credits(receipt)
        self.assertEqual((old.voided, new.voided, new.event_id), (True, False, None))
        send.refresh_from_db()
        self.assertTrue(send.earns_points)
        self.assertFalse(points.external_point_held(self.event, self.recipient))

    def test_unbound_edit_does_not_touch_local_points(self) -> None:
        send = self.send()
        receipt = self.contact()
        points.settle(receipt)
        outcome = points.supersede(
            receipt, self.revision(receipt, contact_reason="FOLLOW_UP"), None
        )
        self.assertEqual(
            (outcome.point, outcome.voided_local, outcome.restored_local),
            (PointStatus.CREDITED, False, 0),
        )
        self.assertFalse(self.entry_for(send).voided)

    def test_followup_holder_does_not_void_local_send_on_merge(self) -> None:
        send = self.send()
        points.settle(self.contact(event=self.event, reason=ContactReason.FOLLOW_UP))
        voided = points.settle_after_merge(self.recipient, {self.recipient.discordId})
        self.assertEqual(voided, 0)
        send.refresh_from_db()
        self.assertTrue(send.earns_points)
