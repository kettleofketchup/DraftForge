from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from cacheops import no_invalidation
from cacheops.conf import settings as cacheops_settings
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from structlog.testing import capture_logs

from app.models import CustomUser
from discordbot import dm_ledger
from discordbot.dm_ledger import DMClaim, DMFinal
from discordbot.models import DiscordDM, DiscordDMOutcome, DMKind, DMSubject
from events.models import Event
from org.api_connections.dm_delivery import build_dm_payload, enqueue_outcome
from org.models import (
    Organization,
    OrgApiConnection,
    OrgApiDmDelivery,
    OrgFeature,
    OrgUser,
)
from tournament.models import Tournament


class DmDeliveryTests(TestCase):
    def setUp(self) -> None:
        self.now = timezone.now()
        self.org = Organization.objects.create(name="DM projection org")
        self.other = Organization.objects.create(name="Other projection org")
        self.admin = CustomUser.objects.create(username="dm-admin", is_staff=True)
        self.user = CustomUser.objects.create(username="dm-member", discordId="12345")
        self.member = OrgUser.objects.create(organization=self.org, user=self.user)
        self.event = Event.objects.create(
            name="Projection event",
            organization=self.org,
            scheduled_at=self.now,
            created_by=self.admin,
        )
        OrgFeature.objects.create(
            organization=self.org, feature="dm_delivery", enabled=True
        )
        self.connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="DM adapter",
            enabled=True,
            dm_delivery_enabled=True,
            dm_delivery_enabled_at=self.now,
            outbound_base_url="https://adapter.example.test",
            outbound_authorizer=self.admin,
        )
        self.req = DMClaim(
            kind=DMKind.SIGNUP_REMINDER,
            idempotency_key="projection",
            claim_token="private-claim",
            discord_user_id="12345",
            recipient_user_id=self.user.pk,
            organization_id=self.org.pk,
            subject_type=DMSubject.EVENT,
            subject_id=self.event.pk,
            context={"discord_event_id": 55, "repeater_id": 99},
        )

    def record(
        self, *, key: str = "projection", status: str = "sent", **changes: object
    ) -> DiscordDMOutcome:
        req = replace(self.req, idempotency_key=key, **changes)
        result = dm_ledger.claim(req, now=self.now)
        if req.initial_status is None:
            dm_ledger.finalize(
                result.id,
                DMFinal(status=status, error_code=42, error="private-error"),
                claim_token=req.claim_token,
                now=self.now,
            )
        return DiscordDMOutcome.objects.get(dm_id=result.id)

    def test_signal_enqueues_once_and_freezes_payload(self) -> None:
        outcome = self.record()
        delivery = OrgApiDmDelivery.objects.get()
        self.assertEqual(enqueue_outcome(outcome), 0)
        dm_ledger.finalize(
            outcome.dm_id,
            DMFinal(status="sent"),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        self.assertEqual(OrgApiDmDelivery.objects.count(), 1)
        self.assertEqual(delivery.payload["delivery_id"], str(delivery.delivery_id))
        self.assertEqual(
            delivery.payload["recipient"],
            {"org_user_id": self.member.pk, "discord_id": "12345"},
        )
        self.assertEqual(
            (
                delivery.dm_id,
                delivery.outcome_id,
                delivery.sequence,
                delivery.dm_status,
            ),
            (outcome.dm_id, outcome.pk, 5, "sent"),
        )
        self.assertEqual(
            (delivery.destination_origin, delivery.config_version),
            ("https://adapter.example.test:443", 1),
        )
        self.user.discordId = "relinked"
        self.user.save(update_fields=["discordId"])
        OrgApiDmDelivery.objects.all().delete()
        self.assertEqual(enqueue_outcome(outcome), 1)
        self.assertEqual(
            OrgApiDmDelivery.objects.get().payload["recipient"]["discord_id"], "12345"
        )
        self.assertNotIn("private", str(delivery.payload))

    def test_status_selection(self) -> None:
        for include_unsent in (False, True):
            self.connection.dm_delivery_config = {"include_unsent": include_unsent}
            self.connection.save(update_fields=["dm_delivery_config"])
            for status in (
                "sent",
                "unknown",
                "failed",
                "skipped_test_mode",
                "skipped_no_discord",
                "skipped_disabled",
            ):
                with self.subTest(include_unsent=include_unsent, status=status):
                    outcome = self.record(
                        key=f"{include_unsent}-{status}", status=status
                    )
                    self.assertEqual(
                        OrgApiDmDelivery.objects.filter(outcome_id=outcome.pk).exists(),
                        include_unsent or status in ("sent", "unknown"),
                    )
        outcome = self.record(key="pending-source")
        pending = SimpleNamespace(
            **{
                field: getattr(outcome, field)
                for field in (
                    "pk",
                    "dm_id",
                    "sequence",
                    "status",
                    "attempt",
                    "recorded_at",
                    "verified_organization_id",
                    "verified_recipient_id",
                    "snapshot",
                )
            }
        )
        pending.status = "pending"
        pending.snapshot = {**outcome.snapshot, "status": "pending"}
        self.assertEqual(enqueue_outcome(pending), 0)

    def test_scope_fails_closed(self) -> None:
        unowned = Tournament.objects.create(name="Unowned", date_played=self.now.date())
        cases = [
            {"subject_type": None, "subject_id": None},
            {"subject_id": self.event.pk + 10000},
            {"subject_type": DMSubject.TOURNAMENT, "subject_id": unowned.pk},
            {"organization_id": self.other.pk},
            {"discord_user_id": "nonmember-address"},
            {"discord_user_id": "", "recipient_user_id": None},
        ]
        for i, changes in enumerate(cases):
            with self.subTest(changes=changes):
                outcome = self.record(key=f"scope-{i}", **changes)
                self.assertFalse(
                    OrgApiDmDelivery.objects.filter(outcome_id=outcome.pk).exists()
                )
        self.assertFalse(OrgApiDmDelivery.objects.exists())

    def test_multi_org_member_reaches_only_subject_org(self) -> None:
        OrgUser.objects.create(organization=self.other, user=self.user)
        OrgFeature.objects.create(
            organization=self.other, feature="dm_delivery", enabled=True
        )
        other_connection = OrgApiConnection.objects.create(
            organization=self.other,
            enabled=True,
            dm_delivery_enabled=True,
            dm_delivery_enabled_at=self.now,
            outbound_authorizer=self.admin,
            outbound_base_url="https://other.example.test",
        )
        self.event.organization = self.other
        self.event.save(update_fields=["organization"])
        outcome = self.record(organization_id=self.other.pk)
        self.assertEqual(
            list(
                OrgApiDmDelivery.objects.filter(outcome_id=outcome.pk).values_list(
                    "connection_id", flat=True
                )
            ),
            [other_connection.pk],
        )

    def test_nonmember_is_excluded(self) -> None:
        self.member.delete()
        self.record()
        self.assertFalse(OrgApiDmDelivery.objects.exists())

    def test_effective_flags_and_kind_filters(self) -> None:
        for i, changes in enumerate(
            (
                {"enabled": False},
                {"dm_delivery_enabled": False},
                {"archived_at": self.now},
                {"dm_delivery_enabled_at": None},
                {"dm_delivery_config": {"kinds": ["lobby_info"]}},
            )
        ):
            with self.subTest(changes=changes), transaction.atomic():
                OrgApiConnection.objects.filter(pk=self.connection.pk).update(**changes)
                self.record(key=f"disabled-{i}")
                self.assertFalse(OrgApiDmDelivery.objects.exists())
                transaction.set_rollback(True)

    def test_outcome_gate_excludes_history(self) -> None:
        outcome = self.record()
        OrgApiDmDelivery.objects.all().delete()
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            dm_delivery_enabled_at=self.now + timedelta(seconds=1)
        )
        self.assertEqual(enqueue_outcome(outcome), 0)
        self.record(key="gap")
        self.assertFalse(OrgApiDmDelivery.objects.exists())
        self.now += timedelta(seconds=2)
        self.record(key="after-reenable")
        self.assertEqual(OrgApiDmDelivery.objects.count(), 1)

    def test_authority_loss_is_not_cleaned_up_on_ledger_path(self) -> None:
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        self.record()
        self.assertFalse(OrgApiDmDelivery.objects.exists())
        self.connection.refresh_from_db()
        self.assertTrue(self.connection.dm_delivery_enabled)

    def test_feature_and_credential_authority(self) -> None:
        OrgFeature.objects.filter(organization=self.org).update(enabled=False)
        self.record(key="locked")
        OrgFeature.objects.filter(organization=self.org).update(enabled=True)
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            outbound_auth="bearer", outbound_credential_owner=self.admin
        )
        self.record(key="no-credential")
        self.assertFalse(OrgApiDmDelivery.objects.exists())

    def test_never_exports_private_kinds(self) -> None:
        for kind, context in (
            (
                "leadership_review",
                {"snapshot_id": 1, "part": 1, "parts": 1, "trait_ids": []},
            ),
            ("test_notification", {}),
        ):
            self.record(key=kind, kind=kind, context=context)
        self.assertFalse(OrgApiDmDelivery.objects.exists())

    def test_enqueue_failure_preserves_journal_and_ledger(self) -> None:
        with (
            capture_logs() as logs,
            patch(
                "org.api_connections.dm_delivery.build_dm_payload",
                side_effect=IntegrityError("private database detail"),
            ),
        ):
            outcome = self.record()
        failed = [
            entry
            for entry in logs
            if entry["event"] == "api_connection_dm_enqueue_failed"
        ]
        self.assertEqual(len(failed), 1)
        self.assertEqual(
            (failed[0]["ledger_id"], failed[0]["log_level"]), (outcome.dm_id, "error")
        )
        self.assertNotIn("private", str(failed[0]))
        self.assertEqual(DiscordDM.objects.get(pk=outcome.dm_id).status, "sent")
        self.assertEqual(DiscordDMOutcome.objects.count(), 1)
        self.assertFalse(OrgApiDmDelivery.objects.exists())
        self.assertFalse(transaction.get_rollback())

    def test_partial_projection_failure_rolls_back_all_connections(self) -> None:
        OrgApiConnection.objects.create(
            organization=self.org,
            enabled=True,
            dm_delivery_enabled=True,
            dm_delivery_enabled_at=self.now,
            outbound_authorizer=self.admin,
            outbound_base_url="https://second.example.test",
        )
        calls = 0

        def fail_second(*args: object, **kwargs: object) -> object:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise IntegrityError("second insert failed")
            return build_dm_payload(*args, **kwargs)

        with patch(
            "org.api_connections.dm_delivery.build_dm_payload", side_effect=fail_second
        ):
            self.record()
        self.assertEqual(DiscordDMOutcome.objects.count(), 1)
        self.assertFalse(OrgApiDmDelivery.objects.exists())

    def test_no_response_path_publication(self) -> None:
        with (
            self.captureOnCommitCallbacks() as callbacks,
            patch(
                "cacheops.query.getting", side_effect=AssertionError("cache touched")
            ),
            patch(
                "kombu.Producer.publish", side_effect=AssertionError("broker touched")
            ),
            patch(
                "common.safe_http.client.request_json",
                side_effect=AssertionError("HTTP touched"),
            ),
        ):
            self.record()
        self.assertEqual(callbacks, [])
        self.assertEqual(OrgApiDmDelivery.objects.count(), 1)

    def test_outcome_rollback_removes_outbox(self) -> None:
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.record()
            self.assertEqual(OrgApiDmDelivery.objects.count(), 1)
            raise RuntimeError("rollback")
        self.assertFalse(DiscordDM.objects.exists())
        self.assertFalse(DiscordDMOutcome.objects.exists())
        self.assertFalse(OrgApiDmDelivery.objects.exists())

    def test_supersession_is_per_ledger_row(self) -> None:
        outcome = self.record(status="unknown")
        unrelated = self.record(key="unrelated")
        older = []
        for sequence, state in enumerate(
            ("pending", "retry", "paused", "in_flight", "applied"), start=10
        ):
            older.append(
                OrgApiDmDelivery.objects.create(
                    connection=self.connection,
                    dm_id=outcome.dm_id,
                    sequence=sequence,
                    outcome_id=outcome.pk,
                    dm_status="unknown",
                    state=state,
                )
            )
        outcome.sequence = 17
        self.assertEqual(enqueue_outcome(outcome), 1)
        for row, expected in zip(
            older, ("superseded", "superseded", "superseded", "in_flight", "applied")
        ):
            row.refresh_from_db()
            self.assertEqual(row.state, expected)
        self.assertEqual(
            OrgApiDmDelivery.objects.get(outcome_id=unrelated.pk).state, "pending"
        )
        self.assertEqual(enqueue_outcome(outcome), 0)

    def test_snapshot_extra_fields_and_invalid_scalars_fail_closed(self) -> None:
        outcome = self.record()
        OrgApiDmDelivery.objects.all().delete()
        original = deepcopy(outcome.snapshot)
        for changes in (
            {"content": "private"},
            {"error_code": "42"},
            {"error_code": True},
            {"status": "failed"},
        ):
            with self.subTest(changes=changes):
                outcome.snapshot = {**original, **changes}
                with self.assertRaises(ValueError):
                    enqueue_outcome(outcome)
                self.assertFalse(OrgApiDmDelivery.objects.exists())


class DmDeliveryFreshMembershipTests(TransactionTestCase):
    def test_cached_removed_member_is_excluded(self) -> None:
        self.assertTrue(
            cacheops_settings.CACHEOPS_ENABLED,
            "cacheops disabled: fresh-read test cannot run",
        )
        now = timezone.now()
        org = Organization.objects.create(name="Fresh DM org")
        admin = CustomUser.objects.create(username="fresh-admin", is_staff=True)
        user = CustomUser.objects.create(username="fresh-member", discordId="777")
        member = OrgUser.objects.create(organization=org, user=user)
        OrgFeature.objects.create(organization=org, feature="dm_delivery", enabled=True)
        OrgApiConnection.objects.create(
            organization=org,
            enabled=True,
            dm_delivery_enabled=True,
            dm_delivery_enabled_at=now,
            outbound_authorizer=admin,
            outbound_base_url="https://fresh.example.test",
        )
        event = Event.objects.create(
            name="Fresh event", organization=org, scheduled_at=now, created_by=admin
        )
        result = dm_ledger.claim(
            DMClaim(
                kind=DMKind.SIGNUP_REMINDER,
                idempotency_key="fresh",
                claim_token="claim",
                discord_user_id="777",
                recipient_user_id=user.pk,
                organization_id=org.pk,
                subject_type=DMSubject.EVENT,
                subject_id=event.pk,
                context={},
            ),
            now=now,
        )
        dm_ledger.finalize(
            result.id, DMFinal(status="sent"), claim_token="claim", now=now
        )
        outcome = DiscordDMOutcome.objects.get(dm_id=result.id)
        OrgApiDmDelivery.objects.all().delete()
        self.assertEqual(
            OrgUser.objects.filter(user_id=user.pk, organization_id=org.pk).first(),
            member,
        )
        with no_invalidation:
            OrgUser.objects.filter(pk=member.pk).delete()
        self.assertEqual(
            OrgUser.objects.filter(user_id=user.pk, organization_id=org.pk).first(),
            member,
        )
        self.assertEqual(enqueue_outcome(outcome), 0)
        self.assertFalse(OrgApiDmDelivery.objects.exists())
