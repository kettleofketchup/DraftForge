from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from time import perf_counter
from typing import Any
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from app.models import CustomUser
from config.promotion_sync import PromotionSyncConfig
from events.models import Event
from org.integration import points, policy_reconciliation
from org.integration.contacts import import_contact_receipts
from org.integration.errors import IntegrationError
from org.integration.policy_reconciliation import (
    ReconciliationError,
    apply_credit_mode_change,
    plan_credit_mode_change,
)
from org.models import (
    ContributionEntry,
    OrgApiConnection,
    OrgApiPromotionAdoption,
    OrgApiPromotionBinding,
    OrgLog,
    OrgUser,
)
from org.models_promotion_policy import PromotionCreditPolicy
from org.models_promotion_sync import (
    AssociationState,
    ExternalPromotionReceipt,
    PointStatus,
    PromotionContactOutbox,
)
from org.tests.test_integration_contacts import GUILD
from org.tests.test_promotion_ledger import _LedgerBase
from org.tests.test_promotion_sync_races import (
    BLOCKED_PROBE,
    WAIT,
    _RaceBase,
    _Worker,
)

OPERATOR = "maintenance-operator"


class _ReconciliationBase(_LedgerBase):
    def setUp(self) -> None:
        super().setUp()
        self.policy = PromotionCreditPolicy.objects.create(organization=self.org)

    def contact(self, source_id: int = 1, **overrides: Any) -> ExternalPromotionReceipt:
        values: dict[str, Any] = {
            "organization": self.org,
            "source": "contact_log",
            "source_contact_id": source_id,
            "recorded_at": datetime(2026, 10, 15, 12, tzinfo=UTC),
            "contact_date_ny": date(2026, 10, 15),
            "contact_method": "DISCORD_DM",
            "contact_reason": "EVENT_INVITE",
            "source_hash": "a" * 64,
            "discord_id": self.recipient.discordId,
            "promoter_discord_id": self.member.discordId,
        }
        values.update(overrides)
        receipt = ExternalPromotionReceipt.objects.create(**values)
        points.settle(receipt)
        return receipt

    def live(self, receipt: ExternalPromotionReceipt) -> list[ContributionEntry]:
        return [entry for entry in self.credits(receipt) if not entry.voided]

    def modes(self, **overrides: Any) -> dict[str, Any]:
        return {
            "expected_mode": "event",
            "expected_revision": 1,
            "desired_mode": "organization",
            **overrides,
        }

    def plan(self, **overrides: Any) -> policy_reconciliation.CreditModePlan:
        return plan_credit_mode_change(self.org, **self.modes(**overrides))

    def apply(self, digest: str, **overrides: Any) -> Any:
        operator = overrides.pop("operator", OPERATOR)
        return apply_credit_mode_change(
            self.org.pk,
            expected_digest=digest,
            operator=operator,
            **self.modes(**overrides),
        )

    def state(self) -> tuple[list[Any], ...]:
        return (
            list(ContributionEntry.objects.nocache().order_by("pk").values()),
            list(OrgLog.objects.order_by("pk").values()),
            list(ExternalPromotionReceipt.objects.order_by("pk").values()),
            list(PromotionCreditPolicy.objects.order_by("pk").values()),
            list(OrgApiPromotionBinding.objects.order_by("pk").values()),
        )


class PolicyReconciliationTests(_ReconciliationBase):
    def test_preview_is_read_only_deterministic_and_reports_months(self) -> None:
        self.contact()
        before = self.state()
        with CaptureQueriesContext(connection) as queries:
            plan = self.plan()
        writes = [
            q["sql"]
            for q in queries
            if q["sql"].lstrip().split()[0].upper() in {"UPDATE", "INSERT", "DELETE"}
        ]
        self.assertEqual(writes, [])
        self.assertEqual(before, self.state())
        self.assertEqual(plan, self.plan())
        self.assertEqual(len(plan.digest), 64)
        self.assertEqual(plan.counts["receipts"], 1)
        self.assertEqual(plan.counts["new_awards"], 1)
        self.assertEqual(plan.counts["credited"], 1)
        self.assertEqual(plan.counts["live_credits"], 0)
        self.assertEqual(plan.counts["voids"], 0)
        self.assertEqual(plan.affected_months, ("2026-10",))
        self.assertEqual(plan.config_mode, "event")
        self.assertFalse(plan.config_aligned)

    def test_empty_org_preview_creates_no_policy(self) -> None:
        self.policy.delete()
        plan = self.plan()
        self.assertEqual(plan.counts["receipts"], 0)
        self.assertFalse(PromotionCreditPolicy.objects.exists())

    def test_event_to_organization_and_back_with_audited_reversals(self) -> None:
        unbound = self.contact(1)
        mapped = self.contact(2, event=self.event)
        self.contact(3, event=self.event)
        followup = self.contact(4, contact_reason="FOLLOW_UP")
        self.contact(5, promoter_discord_id="")
        self.contact(6, contact_reason="GENERAL")
        [old] = self.live(mapped)
        plan = self.plan()
        self.assertEqual(
            {
                k: plan.counts[k]
                for k in (
                    "credited",
                    "uncredited",
                    "duplicate",
                    "not_applicable",
                    "live_credits",
                    "voids",
                    "new_awards",
                )
            },
            {
                "credited": 3,
                "uncredited": 1,
                "duplicate": 1,
                "not_applicable": 1,
                "live_credits": 1,
                "voids": 1,
                "new_awards": 3,
            },
        )
        self.assertEqual(self.apply(plan.digest), plan)
        old.refresh_from_db()
        self.assertTrue(old.voided)
        [reversal] = old.reversals.all()
        self.assertEqual(
            (reversal.points, reversal.occurred_at), (-old.points, old.occurred_at)
        )
        for receipt in (unbound, mapped, followup):
            [credit] = self.live(receipt)
            self.assertIsNone(credit.event_id)
        self.assertEqual(
            set(ExternalPromotionReceipt.objects.values_list("credit_mode", flat=True)),
            {"organization"},
        )
        audit = OrgLog.objects.get(action="reconcile_promotion_credit_mode")
        self.assertEqual(
            (
                audit.details["operator"],
                audit.details["digest"],
                audit.details["old_revision"],
                audit.details["new_revision"],
            ),
            (OPERATOR, plan.digest, 1, 2),
        )
        self.assertEqual(
            OrgLog.objects.filter(details__trigger="credit_mode_reconciled").count(), 6
        )

        back = self.plan(
            expected_mode="organization", expected_revision=2, desired_mode="event"
        )
        self.assertEqual((back.counts["voids"], back.counts["new_awards"]), (3, 1))
        self.apply(
            back.digest,
            expected_mode="organization",
            expected_revision=2,
            desired_mode="event",
        )
        unbound.refresh_from_db()
        self.assertEqual(
            (unbound.point_status, unbound.holds_point, unbound.source_revision),
            (PointStatus.NOT_APPLICABLE, False, 0),
        )
        self.assertEqual(self.live(unbound), [])
        self.assertEqual(self.live(followup), [])
        [credit] = self.live(mapped)
        self.assertEqual(credit.event_id, self.event.pk)
        self.policy.refresh_from_db()
        self.assertEqual((self.policy.credit_mode, self.policy.revision), ("event", 3))

    def test_digest_fences_receipt_identity_local_ledger_and_policy(self) -> None:
        outsider = self.non_member_player("reconcile_outsider")
        receipt = self.contact(event=self.event, promoter_discord_id=outsider.discordId)
        digests = [self.plan().digest]
        receipt.point_reason = "promoter_unresolved"
        receipt.save(update_fields=["point_reason"])
        digests.append(self.plan().digest)
        OrgUser.objects.create(user=outsider, organization=self.org)
        digests.append(self.plan().digest)
        self.raw_send(self.recipient)
        local_plan = self.plan()
        self.assertEqual(local_plan.counts["voided_local"], 1)
        digests.append(local_plan.digest)
        CustomUser.objects.filter(pk=outsider.pk).update(discordId="990000000000000098")
        digests.append(self.plan().digest)
        self.assertEqual(len(set(digests)), 5)
        before = self.state()
        with self.assertRaisesMessage(ReconciliationError, "stale_plan"):
            self.apply(digests[0])
        with self.assertRaisesMessage(ReconciliationError, "stale_policy"):
            self.apply(digests[-1], expected_revision=2)
        with self.assertRaisesMessage(ReconciliationError, "stale_policy"):
            self.plan(expected_mode="organization")
        self.assertEqual(before, self.state())

    def test_apply_requires_operator_and_digest(self) -> None:
        self.contact()
        digest = self.plan().digest
        before = self.state()
        for overrides, code in (
            ({"operator": ""}, "operator_required"),
            ({"operator": "  "}, "operator_required"),
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaisesMessage(ReconciliationError, code):
                    self.apply(digest, **overrides)
        with self.assertRaisesMessage(ReconciliationError, "expected_digest_required"):
            self.apply("")
        self.assertEqual(before, self.state())

    def test_command_is_dry_run_unless_apply_with_digest_and_operator(self) -> None:
        self.contact()
        flags = [
            "--organization",
            str(self.org.pk),
            "--expected-mode",
            "event",
            "--expected-revision",
            "1",
            "--desired-mode",
            "organization",
        ]
        before = self.state()
        out = StringIO()
        call_command("reconcile_promotion_credit_mode", *flags, stdout=out)
        self.assertIn('"dry_run": true', out.getvalue())
        self.assertIn(self.plan().digest, out.getvalue())
        self.assertEqual(before, self.state())
        for extra in (
            ["--apply"],
            ["--apply", "--operator", OPERATOR],
            ["--apply", "--expected-digest", self.plan().digest],
        ):
            with self.subTest(extra=extra), self.assertRaises(CommandError):
                call_command(
                    "reconcile_promotion_credit_mode", *flags, *extra, stdout=StringIO()
                )
        self.assertEqual(before, self.state())
        call_command(
            "reconcile_promotion_credit_mode",
            *flags,
            "--apply",
            "--expected-digest",
            self.plan().digest,
            "--operator",
            OPERATOR,
            stdout=StringIO(),
        )
        self.policy.refresh_from_db()
        self.assertEqual(self.policy.revision, 2)

    def test_noop_has_zero_churn(self) -> None:
        receipt = self.contact(event=self.event)
        before = self.state()
        plan = self.plan(desired_mode="event")
        self.assertEqual((plan.counts["voids"], plan.counts["new_awards"]), (0, 0))
        self.assertEqual(plan.affected_months, ())
        self.apply(plan.digest, desired_mode="event")
        self.assertEqual(before, self.state())
        self.assertEqual(len(self.live(receipt)), 1)

    def test_mid_settlement_failure_rolls_back_everything(self) -> None:
        self.contact(1, event=self.event)
        self.contact(2)
        plan = self.plan()
        before = self.state()
        original = points.settle
        calls = 0

        def fail_second(receipt: ExternalPromotionReceipt) -> points.PointOutcome:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("injected settlement failure")
            return original(receipt)

        with patch.object(points, "settle", fail_second):
            with self.assertRaisesMessage(RuntimeError, "injected"):
                self.apply(plan.digest)
        self.assertEqual(calls, 2)
        self.assertEqual(before, self.state())

    def test_divergence_from_plan_rolls_back(self) -> None:
        self.contact()
        plan = self.plan()
        before = self.state()
        with patch.object(points, "settle", lambda receipt: None):
            with self.assertRaisesMessage(ReconciliationError, "plan_divergence"):
                self.apply(plan.digest)
        self.assertEqual(before, self.state())

    def test_retained_legacy_credit_after_event_deletion_is_replaced_once(self) -> None:
        receipt = self.contact(event=self.event)
        [old] = self.live(receipt)
        self.event.delete()
        receipt.refresh_from_db()
        self.assertEqual(
            (receipt.event_id, receipt.point_status),
            (None, PointStatus.NOT_APPLICABLE),
        )
        plan = self.plan()
        self.assertEqual((plan.counts["voids"], plan.counts["new_awards"]), (1, 1))
        self.apply(plan.digest)
        old.refresh_from_db()
        self.assertTrue(old.voided)
        [new] = self.live(receipt)
        self.assertNotEqual(new.pk, old.pk)
        self.assertEqual(
            sum(ContributionEntry.objects.nocache().values_list("points", flat=True)),
            old.points,
        )

    def test_quarantined_identity_stays_frozen_and_settles_by_policy(self) -> None:
        receipt = self.contact(
            association_state=AssociationState.QUARANTINED,
            association_reason="discord_owner_changed",
            user=self.recipient,
        )
        plan = self.plan()
        self.assertEqual(plan.counts["new_awards"], 1)
        self.apply(plan.digest)
        receipt.refresh_from_db()
        self.assertEqual(
            (receipt.user_id, receipt.association_state, receipt.point_status),
            (self.recipient.pk, "quarantined", PointStatus.CREDITED),
        )
        [credit] = self.live(receipt)
        self.assertEqual(credit.org_user.user_id, self.member.pk)

    def test_local_displacement_and_echo_survive_both_directions(self) -> None:
        send = self.send()
        receipt = self.contact(5, event=self.event)
        local = self.entry_for(send)
        local.refresh_from_db()
        self.assertTrue(local.voided)
        echo_send = self.send(self.users["member"])
        PromotionContactOutbox.objects.filter(local_send_id=echo_send.pk).update(
            state="applied", applied_contact_log_id=7
        )
        echo = self.contact(7, event=self.event, discord_id=self.member.discordId)
        self.assertEqual(echo.point_status, PointStatus.ECHO)
        for modes in (
            {},
            {
                "expected_mode": "organization",
                "expected_revision": 2,
                "desired_mode": "event",
            },
        ):
            plan = self.plan(**modes)
            self.assertEqual(
                (
                    plan.counts["voided_local"],
                    plan.counts["restored_local"],
                    plan.counts["echo"],
                ),
                (0, 0, 1),
            )
            self.apply(plan.digest, **modes)
            local.refresh_from_db()
            echo.refresh_from_db()
            self.assertTrue(local.voided)
            self.assertEqual(echo.point_status, PointStatus.ECHO)
            self.assertEqual(len(self.live(receipt)), 1)

    def test_quarantined_holder_replay_after_reconciliation_has_no_ledger_churn(
        self,
    ) -> None:
        send = self.send()
        entry = self.entry(1, self.recipient, promoter=self.member)
        self.imported([entry])
        holder = self.receipt(1)
        holder.association_state = AssociationState.QUARANTINED
        holder.association_reason = "discord_owner_changed"
        holder.save(update_fields=["association_state", "association_reason"])
        frozen = (holder.user_id, holder.org_user_id, holder.association_reason)
        local = self.entry_for(send)
        for modes in (
            {},
            {
                "expected_mode": "organization",
                "expected_revision": 2,
                "desired_mode": "event",
            },
        ):
            with self.subTest(modes=modes):
                plan = self.plan(**modes)
                self.assertEqual(plan.counts["restored_local"], 0)
                self.assertEqual(plan.counts["voided_local"], 0)
                self.assertEqual(plan.counts["new_awards"], 1)
                self.apply(plan.digest, **modes)
                holder.refresh_from_db()
                [credit] = self.live(holder)
                self.assertTrue(holder.holds_point)
                before = list(
                    ContributionEntry.objects.nocache().order_by("pk").values()
                )
                binding = settings.PROMOTION_SYNC.for_org(self.org.pk)
                assert binding is not None
                config = PromotionSyncConfig(
                    bindings=(replace(binding, credit_mode=plan.desired_mode),)
                )
                with override_settings(PROMOTION_SYNC=config):
                    replay = self.imported([entry])
                self.assertEqual(replay["results"][0]["status"], "quarantined")
                self.assertEqual(replay["results"][0]["point"], "credited")
                self.assertEqual(
                    list(ContributionEntry.objects.nocache().order_by("pk").values()),
                    before,
                )
                holder.refresh_from_db()
                self.assertEqual(
                    (holder.user_id, holder.org_user_id, holder.association_reason),
                    frozen,
                )
                self.assertEqual(self.live(holder), [credit])
                local.refresh_from_db()
                send.refresh_from_db()
                self.assertTrue(local.voided)
                self.assertFalse(send.earns_points)

    def test_adopted_binding_mode_moves_with_policy(self) -> None:
        stream = OrgApiConnection.objects.create(organization=self.org, name="Stream")
        binding = OrgApiPromotionBinding.objects.create(
            organization=self.org, connection=stream, guild_id=GUILD
        )
        OrgApiPromotionAdoption.objects.create(
            organization=self.org, connection=stream, adopted_by=self.admin
        )
        self.contact()
        plan = self.plan()
        self.assertEqual(plan.config_mode, "event")
        self.apply(plan.digest)
        binding.refresh_from_db()
        self.assertEqual(binding.credit_mode, "organization")
        self.assertTrue(
            self.plan(
                expected_mode="organization",
                expected_revision=2,
                desired_mode="organization",
            ).config_aligned
        )

    def test_deployment_config_mismatch_keeps_imports_closed_until_aligned(
        self,
    ) -> None:
        self.imported([self.entry(1, self.recipient, promoter=self.member)])
        plan = self.plan()
        self.apply(plan.digest)
        with self.assertRaises(IntegrationError) as caught:
            import_contact_receipts(
                self.org, self.batch([self.entry(2, self.recipient)])
            )
        self.assertEqual(caught.exception.code, "credit_mode_mismatch")
        self.assertEqual(ExternalPromotionReceipt.objects.count(), 1)

    def test_receipt_limit_boundary(self) -> None:
        seed = self.contact()
        fields = {
            f.attname: getattr(seed, f.attname)
            for f in seed._meta.concrete_fields
            if not f.primary_key
        }
        seed.delete()
        ExternalPromotionReceipt.objects.bulk_create(
            [
                ExternalPromotionReceipt(**{**fields, "source_contact_id": i})
                for i in range(1, policy_reconciliation.MAX_RECEIPTS + 1)
            ]
        )
        started = perf_counter()
        plan = self.plan()
        planned = perf_counter() - started
        self.assertEqual(plan.counts["receipts"], 1000)
        self.contact(1001)
        before = self.state()
        with self.assertRaisesMessage(ReconciliationError, "reconciliation_too_large"):
            self.plan()
        with self.assertRaisesMessage(ReconciliationError, "reconciliation_too_large"):
            self.apply(plan.digest)
        self.assertEqual(before, self.state())
        ExternalPromotionReceipt.objects.filter(source_contact_id=1001).delete()
        started = perf_counter()
        self.apply(plan.digest)
        applied = perf_counter() - started
        print(f"\nreconciliation_1000 preview_s={planned:.2f} apply_s={applied:.2f}")
        self.assertEqual(
            ContributionEntry.objects.nocache().filter(voided=False).count(), 1000
        )

    def test_event_limit_boundary(self) -> None:
        now = timezone.now()
        events = Event.objects.bulk_create(
            [
                Event(
                    organization=self.org,
                    name=f"Limit {i}",
                    scheduled_at=now + timedelta(days=1),
                    created_by=self.admin,
                )
                for i in range(policy_reconciliation.MAX_EVENTS + 1)
            ]
        )
        for i, event in enumerate(events[:-1], 1):
            ExternalPromotionReceipt.objects.create(
                organization=self.org,
                source="contact_log",
                source_contact_id=i,
                recorded_at=now,
                contact_date_ny=now.date(),
                contact_method="DISCORD_DM",
                contact_reason="GENERAL",
                source_hash="b" * 64,
                discord_id=self.recipient.discordId,
                event=event,
            )
        with CaptureQueriesContext(connection) as queries:
            plan = self.plan()
        self.assertEqual(len(plan.event_ids), 500)
        self.apply(plan.digest)
        print(f"\nreconciliation_500_events preview_queries={len(queries)}")
        ExternalPromotionReceipt.objects.create(
            organization=self.org,
            source="contact_log",
            source_contact_id=999,
            recorded_at=now,
            contact_date_ny=now.date(),
            credit_mode="organization",
            contact_method="DISCORD_DM",
            contact_reason="GENERAL",
            source_hash="b" * 64,
            discord_id=self.recipient.discordId,
            event=events[-1],
        )
        with self.assertRaisesMessage(ReconciliationError, "reconciliation_too_large"):
            self.plan(expected_mode="organization", expected_revision=2)


class ReconciliationLockTests(_RaceBase):
    def test_import_waits_for_apply_then_fails_closed_on_config_mismatch(self) -> None:
        import_contact_receipts(
            self.org, self.payload([self.entry(promoter=self.promoter.discordId)])
        )
        modes = {
            "expected_mode": "event",
            "expected_revision": 1,
            "desired_mode": "organization",
        }
        plan = plan_credit_mode_change(self.org, **modes)
        wrapper, inside, release = self.paused(policy_reconciliation._execute)
        later = self.payload([self.entry(9002, promoter=self.promoter.discordId)])
        with patch.object(policy_reconciliation, "_execute", wrapper):
            applier = _Worker(
                lambda: apply_credit_mode_change(
                    self.org.pk, expected_digest=plan.digest, operator=OPERATOR, **modes
                )
            )
            importer = _Worker(lambda: import_contact_receipts(self.org, later))
            applier.start()
            try:
                self.assertTrue(inside.wait(WAIT), applier.error)
                importer.start()
                self.assertFalse(importer.finished.wait(BLOCKED_PROBE))
            finally:
                release.set()
                applier.join(WAIT)
                if importer.ident is not None:
                    importer.join(WAIT)
        self.assertIsNone(applier.error)
        self.assertIsInstance(importer.error, IntegrationError)
        self.assertEqual(importer.error.code, "credit_mode_mismatch")
        self.assertEqual(ExternalPromotionReceipt.objects.count(), 1)
        config = PromotionSyncConfig.from_env(
            environ={
                "PROMOTION_SYNC_BINDINGS": (
                    f'[{{"org_id": "{self.org.pk}", "guild_id": "770000000000000002", '
                    f'"credit_mode": "organization", "events": []}}]'
                )
            }
        )
        with override_settings(PROMOTION_SYNC=config):
            later["entries"][0]["occasion_id"] = None
            result = import_contact_receipts(self.org, later)
        self.assertEqual(result["credited"], 1)
