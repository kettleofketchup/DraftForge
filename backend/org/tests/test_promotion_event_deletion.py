import json
from typing import Any
from unittest.mock import patch

from django.db import transaction
from django.db.models import Sum

from events.models import Event
from org.contributions.kinds import ContributionKind
from org.integration import event_deletion, points
from org.models import ContributionEntry, Organization, OrgLog, OrgUser
from org.models_promotion_policy import CreditMode
from org.models_promotion_sync import (
    AssociationReason,
    AssociationState,
    ExternalPromotionReceipt,
    OutboxState,
    PointStatus,
    PromotionContactOutbox,
)
from org.tests.test_integration_contacts import GUILD_ONLY_ID, age_import
from org.tests.test_promotion_organization_lifecycle import _OrganizationLifecycleBase

DELETE_PATHS = ("instance", "queryset")


class _DeletionBase(_OrganizationLifecycleBase):
    def delete_event(self, how: str = "instance") -> None:
        if how == "instance":
            Event.objects.nocache().get(pk=self.event.pk).delete()
        else:
            Event.objects.filter(pk=self.event.pk).delete()

    def replay(self, source_id: int, **overrides: Any) -> dict[str, Any]:
        receipt = self.receipt(source_id)
        promoter = receipt.promoter_discord_id or None
        return self.imported(
            [self.entry(source_id, receipt.discord_id, promoter=promoter, **overrides)]
        )

    def ledger(self) -> list[tuple[int, int, bool]]:
        return list(
            ContributionEntry.objects.nocache()
            .order_by("pk")
            .values_list("pk", "points", "voided")
        )

    def org_total(self) -> int:
        return (
            ContributionEntry.objects.nocache()
            .filter(organization=self.org)
            .aggregate(total=Sum("points"))["total"]
            or 0
        )

    def deletion_audits(self) -> dict[int, dict[str, Any]]:
        return {
            log.details["source_contact_id"]: log.details
            for log in OrgLog.objects.filter(action="update_external_contact")
            if log.details.get("trigger") == "event_deleted"
        }


class OrganizationEventDeletionTests(_DeletionBase):
    def _assert_preserved(self, how: str, reason: str) -> None:
        receipt = self.contact(contact_reason=reason)
        [credit] = self.credits(receipt)
        before = self.ledger()
        self.delete_event(how)
        receipt.refresh_from_db()
        self.assertEqual(
            (receipt.event_id, receipt.point_status, receipt.holds_point),
            (None, PointStatus.CREDITED, True),
        )
        self.assertEqual(self.ledger(), before)
        kept = ContributionEntry.objects.nocache().get(pk=credit.pk)
        self.assertEqual(
            (kept.org_user_id, kept.points, kept.occurred_at, kept.voided),
            (credit.org_user_id, 7, credit.occurred_at, False),
        )
        audit = self.deletion_audits()[8021]
        self.assertEqual(audit["old_event_id"], self.event.pk)
        self.assertEqual(audit["previous_status"], PointStatus.CREDITED)
        self.assertEqual(audit["point"], PointStatus.CREDITED)
        self.assertEqual(audit["live_credit_ids"], [credit.pk])
        body = self.replay(8021, contact_reason=reason)
        self.assertEqual(body["results"][0]["status"], "unchanged")
        self.assertEqual(body["results"][0]["point"], "credited")
        self.assertEqual(self.ledger(), before)

    def test_org_event_delete_preserves_same_live_entry_and_replay(self) -> None:
        for how in DELETE_PATHS:
            for reason in ("EVENT_INVITE", "FOLLOW_UP"):
                with self.subTest(how=how, reason=reason):
                    sid = transaction.savepoint()
                    try:
                        self.event = Event.objects.nocache().get(pk=self.event.pk)
                        self._assert_preserved(how, reason)
                    finally:
                        transaction.savepoint_rollback(sid)

    def test_org_uncredited_holder_stays_enrichable_after_delete(self) -> None:
        outsider = self.non_member_player("org_delete_outsider")
        receipt = self.contact(promoter=outsider)
        self.delete_event()
        receipt.refresh_from_db()
        self.assertEqual(
            (receipt.point_status, receipt.holds_point),
            (PointStatus.UNCREDITED, True),
        )
        OrgUser.objects.create(organization=self.org, user=outsider)
        body = self.replay(8021)
        self.assertEqual(body["results"][0]["point"], "credited")
        [credit] = self.credits(receipt)
        self.assertIsNone(credit.event_id)
        self.replay(8021)
        self.assertEqual(len(self.credits(receipt)), 1)

    def test_duplicates_settle_independently_once_after_guard_release(self) -> None:
        send = self.send()
        holder = self.contact(8021)
        self.assertTrue(self.entry_for(send).voided)
        eligible = self.contact(8022)
        unresolved = self.contact(8023, promoter=None)
        echo = self.contact(8024)
        quarantined = self.contact(8025)
        retracted = self.contact(8026)
        legacy = self.contact(8027)
        for receipt in (eligible, unresolved, echo, quarantined, retracted, legacy):
            self.assertEqual(receipt.point_status, PointStatus.DUPLICATE)
        PromotionContactOutbox.objects.filter(local_send_id=send.pk).update(
            state=OutboxState.APPLIED, applied_contact_log_id=8024
        )
        ExternalPromotionReceipt.objects.filter(pk=quarantined.pk).update(
            association_state=AssociationState.QUARANTINED,
            association_reason=AssociationReason.DISCORD_OWNER_CHANGED,
            user=None,
        )
        points.retract(retracted)
        with ExternalPromotionReceipt.credit_mode_update():
            legacy.credit_mode = CreditMode.EVENT
            legacy.save(update_fields=["credit_mode"])
        [holder_credit] = self.credits(holder)

        self.delete_event()

        expected = {
            8021: (PointStatus.CREDITED, True),
            8022: (PointStatus.CREDITED, True),
            8023: (PointStatus.UNCREDITED, True),
            8024: (PointStatus.ECHO, False),
            8025: (PointStatus.DUPLICATE, False),
            8026: (PointStatus.RETRACTED, False),
            8027: (PointStatus.NOT_APPLICABLE, False),
        }
        for source_id, state in expected.items():
            receipt = self.receipt(source_id)
            self.assertIsNone(receipt.event_id)
            self.assertEqual((receipt.point_status, receipt.holds_point), state)
        self.assertEqual(self.receipt(8024).origin_send_id, send.pk)
        [new_credit] = self.credits(eligible)
        self.assertEqual(
            (new_credit.points, new_credit.event_id, new_credit.occurred_at),
            (7, None, eligible.recorded_at),
        )
        self.assertEqual(self.credits(holder), [holder_credit])
        for receipt in (unresolved, echo, quarantined, legacy):
            self.assertEqual(self.credits(receipt), [])
        self.assertEqual(
            list(
                ContributionEntry.objects.nocache()
                .filter(kind=ContributionKind.PROMO_RESTORE)
                .values_list("pk", flat=True)
            ),
            [],
        )
        audits = self.deletion_audits()
        self.assertEqual(set(audits), set(expected))
        self.assertEqual(audits[8022]["previous_status"], PointStatus.DUPLICATE)
        self.assertEqual(audits[8022]["guard_holder_source_id"], 8021)
        self.assertEqual(audits[8022]["guard_event_id"], self.event.pk)
        self.assertNotIn(holder.discord_id, json.dumps(audits))
        self.assertNotIn(self.member.discordId, json.dumps(audits))
        self.assertEqual(audits[8022]["point"], PointStatus.CREDITED)
        self.assertEqual(self.org_total(), 14)

        before = self.ledger()
        for source_id in (8021, 8022, 8023):
            self.replay(source_id)
        self.assertEqual(self.ledger(), before)

    def test_retained_org_credit_can_be_retracted_and_edited(self) -> None:
        retracted = self.contact(8021)
        edited = self.contact(8022, contact_reason="FOLLOW_UP")
        [r_credit] = self.credits(retracted)
        [e_credit] = self.credits(edited)
        self.delete_event()
        for receipt in (retracted, edited):
            age_import(receipt.pk)
        body = self.imported(
            [
                self.entry(
                    8022,
                    self.recipient,
                    promoter=self.promoter,
                    contact_reason="FOLLOW_UP",
                )
            ],
            after=8020,
            through=8022,
        )
        self.assertEqual((body["retracted"], body["updated"]), (1, 1))
        [void] = self.reversals(r_credit, ContributionKind.PROMO_VOID)
        self.assertEqual((void.points, void.occurred_at), (-7, r_credit.occurred_at))
        e_credit.refresh_from_db()
        self.assertTrue(e_credit.voided)
        live = [c for c in self.credits(edited) if not c.voided]
        self.assertEqual([c.org_user.user_id for c in live], [self.promoter.pk])
        self.assertEqual(self.org_total(), 7)

    def test_delete_transition_failure_rolls_back_event_and_ledger(self) -> None:
        holder = self.contact(8021)
        duplicate = self.contact(8022)
        before = self.ledger()
        with patch.object(points, "settle", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError), transaction.atomic():
                self.delete_event()
        self.assertTrue(Event.objects.filter(pk=self.event.pk).exists())
        holder.refresh_from_db()
        duplicate.refresh_from_db()
        self.assertEqual(holder.event_id, self.event.pk)
        self.assertEqual(duplicate.point_status, PointStatus.DUPLICATE)
        self.assertEqual(self.ledger(), before)
        self.assertEqual(self.deletion_audits(), {})

    def test_org_cascade_deletes_events_and_receipts(self) -> None:
        self.contact(8021)
        self.contact(8022)
        Organization.objects.filter(pk=self.org.pk).delete()
        self.assertFalse(ExternalPromotionReceipt.objects.exists())
        self.assertFalse(Event.objects.filter(pk=self.event.pk).exists())


class LegacyEventDeletionTests(_DeletionBase):
    credit_mode: str = CreditMode.EVENT

    def test_legacy_event_delete_keeps_credit_without_reaward(self) -> None:
        self.imported(
            [
                self.entry(8021, self.recipient, promoter=self.member),
                self.entry(8022, self.recipient, promoter=self.member),
            ]
        )
        holder = self.receipt(8021)
        [credit] = self.credits(holder)
        self.assertEqual(self.receipt(8022).point_status, PointStatus.DUPLICATE)
        self.delete_event()
        for source_id in (8021, 8022):
            receipt = self.receipt(source_id)
            self.assertEqual(
                (receipt.event_id, receipt.point_status, receipt.holds_point),
                (None, PointStatus.NOT_APPLICABLE, False),
            )
        credit.refresh_from_db()
        self.assertEqual(
            (credit.event_id, credit.points, credit.voided), (None, 7, False)
        )
        before = self.ledger()
        body = self.imported(
            [
                self.entry(8021, self.recipient, promoter=self.member),
                self.entry(8022, self.recipient, promoter=self.member),
            ]
        )
        self.assertEqual(self.statuses(body), ["unchanged", "unchanged"])
        self.assertEqual(self.ledger(), before)

    def test_legacy_retracted_stays_retracted_and_retained_credit_corrects(
        self,
    ) -> None:
        self.imported(
            [
                self.entry(8021, self.recipient, promoter=self.member),
                self.entry(8022, GUILD_ONLY_ID, promoter=self.member),
            ]
        )
        points.retract(self.receipt(8022))
        [credit] = self.credits(self.receipt(8021))
        self.delete_event()
        self.assertEqual(self.receipt(8022).point_status, PointStatus.RETRACTED)
        age_import(self.receipt(8021).pk)
        body = self.imported([], after=8020, through=8021)
        self.assertEqual(body["retracted"], 1)
        [void] = self.reversals(credit, ContributionKind.PROMO_VOID)
        self.assertEqual((void.points, void.occurred_at), (-7, credit.occurred_at))
        self.assertEqual(self.org_total(), 0)


class EventDeletionLockOrderTests(_DeletionBase):
    def test_multi_event_delete_locks_org_then_events_ascending(self) -> None:
        self.contact(8021)
        calls: list[tuple[str, int]] = []
        real_org_lock = event_deletion.lock_organization
        real_event_lock = event_deletion.lock_event

        def lock_org(pk: int) -> None:
            calls.append(("org", pk))
            real_org_lock(pk)

        def lock_event(pk: int) -> None:
            calls.append(("event", pk))
            real_event_lock(pk)

        ids = sorted([self.event.pk, self.completed_event.pk])
        with (
            patch.object(event_deletion, "lock_organization", lock_org),
            patch.object(event_deletion, "lock_event", lock_event),
        ):
            Event.objects.filter(pk__in=list(reversed(ids))).delete()
        self.assertEqual(
            calls[:3],
            [("org", self.org.pk), ("event", ids[0]), ("event", ids[1])],
        )
