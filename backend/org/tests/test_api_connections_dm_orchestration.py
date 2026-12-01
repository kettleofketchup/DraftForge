from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

from django.db import OperationalError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.internal_client import org_api_sync as sync_client
from app.internal_client import transport
from config import tasks_org_api_sync as tasks
from discordbot import dm_ledger
from discordbot.dm_ledger import DMFinal
from discordbot.models import DiscordDM, DiscordDMOutcome
from discordbot.tests.ledger_bridge import BridgeResponse
from org.api_connections import orchestration
from org.api_connections.dm_delivery import build_dm_payload, enqueue_outcome
from org.api_connections.dm_reconcile import purge_dm_history, reconcile_dm_outcomes
from org.api_connections.runs import outbound_busy
from org.api_connections.types import DmDeliveryPayload, DmOutcomeRecord
from org.models import OrgApiConnection, OrgApiDmDelivery, OrgUser
from org.tests import test_api_connections_dm_delivery as fixtures
from org.tests.test_api_connections_push import FakeRemote, echo_ack


@override_settings(ORG_API_SCHEDULED_PULLS=False)
class DmOrchestrationTests(TestCase):
    setUp = fixtures.DmDeliveryTests.setUp
    record = fixtures.DmDeliveryTests.record

    def age(self) -> None:
        self.now += timedelta(seconds=6)

    def test_reconcile_recovers_fast_path_failure_once(self) -> None:
        with patch(
            "org.api_connections.dm_delivery.enqueue_outcome",
            side_effect=OperationalError,
        ):
            outcome = self.record()
        self.assertEqual(OrgApiDmDelivery.objects.count(), 0)
        self.age()
        with patch(
            "org.api_connections.dm_reconcile.mark_outcomes_reconciled",
            side_effect=OperationalError,
        ):
            self.assertEqual(reconcile_dm_outcomes(now=self.now), 0)
        self.assertEqual(OrgApiDmDelivery.objects.count(), 0)
        self.assertEqual(reconcile_dm_outcomes(now=self.now), 1)
        self.assertEqual(reconcile_dm_outcomes(now=self.now), 0)
        dm_ledger.finalize(
            outcome.dm_id,
            DMFinal(status="sent"),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        self.assertEqual(OrgApiDmDelivery.objects.count(), 1)
        self.assertEqual(
            OrgApiDmDelivery.objects.get().payload["recipient"]["discord_id"], "12345"
        )

    def test_reconcile_snapshot_survives_reclaim(self) -> None:
        self.connection.dm_delivery_config = {"include_unsent": True}
        self.connection.save(update_fields=["dm_delivery_config"])
        claim = dm_ledger.claim(self.req, now=self.now)
        with patch(
            "org.api_connections.dm_delivery.enqueue_outcome",
            side_effect=OperationalError,
        ):
            dm_ledger.finalize(
                claim.id,
                DMFinal(status="failed", error_class="pre_send"),
                claim_token=self.req.claim_token,
                now=self.now,
            )
        outcome = DiscordDMOutcome.objects.get()
        original = outcome.snapshot
        reclaimed = dm_ledger.claim(
            replace(
                self.req, claim_token="new-token", context={"discord_event_id": 999}
            ),
            now=self.now,
        )
        self.assertTrue(reclaimed.granted)
        self.assertEqual(DiscordDM.objects.get(pk=claim.id).status, "pending")
        self.age()
        self.assertEqual(reconcile_dm_outcomes(now=self.now), 1)
        payload = OrgApiDmDelivery.objects.get().payload
        self.assertEqual(
            (payload["dm"]["status"], payload["dm"]["attempt"]), ("failed", 1)
        )
        self.assertEqual(payload["subject"]["discord_event_id"], 55)
        outcome.refresh_from_db()
        self.assertEqual(outcome.snapshot, original)

    def test_reconcile_rolls_back_all_connection_enqueues(self) -> None:
        self.record()
        OrgApiDmDelivery.objects.all().delete()
        other = OrgApiConnection.objects.create(
            organization=self.org,
            name="Second DM adapter",
            enabled=True,
            dm_delivery_enabled=True,
            dm_delivery_enabled_at=self.now,
            outbound_base_url="https://second.example.test",
            outbound_authorizer=self.admin,
        )
        self.age()

        def fail_second(
            outcome: DmOutcomeRecord,
            *,
            connection: OrgApiConnection,
            org_user: OrgUser,
            delivery_id: UUID,
        ) -> DmDeliveryPayload:
            if connection.pk == other.pk:
                raise OperationalError("temporary")
            return build_dm_payload(
                outcome,
                connection=connection,
                org_user=org_user,
                delivery_id=delivery_id,
            )

        with patch(
            "org.api_connections.dm_delivery.build_dm_payload", side_effect=fail_second
        ):
            self.assertEqual(reconcile_dm_outcomes(now=self.now), 0)
        self.assertFalse(OrgApiDmDelivery.objects.exists())
        self.assertIsNone(DiscordDMOutcome.objects.get().reconciled_at)
        self.assertEqual(reconcile_dm_outcomes(now=self.now), 1)
        self.assertEqual(OrgApiDmDelivery.objects.count(), 2)

    def test_reconcile_continues_and_finds_late_lower_id(self) -> None:
        first = self.record(key="first")
        second = self.record(key="second")
        OrgApiDmDelivery.objects.all().delete()
        self.age()

        def fail_first(outcome: DiscordDMOutcome) -> int:
            if outcome.pk == first.pk:
                raise OperationalError("temporary")
            return enqueue_outcome(outcome)

        with patch(
            "org.api_connections.dm_reconcile.enqueue_outcome", side_effect=fail_first
        ):
            self.assertEqual(reconcile_dm_outcomes(now=self.now), 1)
        self.assertEqual(
            list(OrgApiDmDelivery.objects.values_list("outcome_id", flat=True)),
            [second.pk],
        )
        self.assertEqual(reconcile_dm_outcomes(now=self.now), 1)
        self.assertEqual(OrgApiDmDelivery.objects.count(), 2)

    def test_reconcile_age_limit_gate_and_expiry(self) -> None:
        self.record(key="recent")
        self.assertEqual(reconcile_dm_outcomes(now=self.now), 0)
        self.age()
        self.connection.dm_delivery_enabled_at = self.now
        self.connection.save(update_fields=["dm_delivery_enabled_at"])
        OrgApiDmDelivery.objects.all().delete()
        self.assertEqual(reconcile_dm_outcomes(now=self.now, limit=1), 1)
        self.assertFalse(OrgApiDmDelivery.objects.exists())
        claim = dm_ledger.claim(self.req, now=self.now)
        dm_ledger.mark_sending(
            claim.id,
            claim_token=self.req.claim_token,
            now=self.now - timedelta(minutes=31),
        )
        reconcile_dm_outcomes(now=self.now)
        self.assertEqual(DiscordDM.objects.get(pk=claim.id).status, "unknown")

    def test_retention_is_bounded_and_preserves_paused_and_unmarked(self) -> None:
        for key in ("applied", "superseded", "canceled", "paused", "recent"):
            self.record(key=key)
        old = self.now - timedelta(days=31)
        for delivery, state in zip(
            OrgApiDmDelivery.objects.order_by("pk"),
            ("applied", "superseded", "canceled", "paused", "applied"),
            strict=True,
        ):
            OrgApiDmDelivery.objects.filter(pk=delivery.pk).update(
                state=state,
                updated_at=(
                    self.now
                    if delivery.dm_id
                    == DiscordDM.objects.get(idempotency_key="recent").pk
                    else old
                ),
            )
        DiscordDMOutcome.objects.exclude(dm__idempotency_key="paused").update(
            reconciled_at=old
        )
        self.assertEqual(purge_dm_history(now=self.now, limit=2), 4)
        self.assertEqual(purge_dm_history(now=self.now, limit=500), 3)
        self.assertEqual(
            set(OrgApiDmDelivery.objects.values_list("state", flat=True)),
            {"paused", "applied"},
        )
        self.assertEqual(DiscordDMOutcome.objects.count(), 1)

    def test_cleanup_worker_schedules_batches_until_caught_up(self) -> None:
        for deleted in (0, 499, 500, 1000, 1500):
            with (
                self.subTest(deleted=deleted),
                patch.object(sync_client, "cleanup", return_value={"deleted": deleted}),
                patch.object(tasks.org_api_sync_cleanup, "delay") as publish,
            ):
                self.assertEqual(tasks.org_api_sync_cleanup(), {"deleted": deleted})
                self.assertEqual(publish.call_count, int(deleted >= 500))

    def test_burst_refill_cap_and_future_retry(self) -> None:
        for index in range(11):
            self.record(key=str(index))
        future = OrgApiDmDelivery.objects.order_by("pk").last()
        assert future is not None
        OrgApiDmDelivery.objects.filter(pk=future.pk).update(
            state="retry", due_at=self.now + timedelta(hours=1)
        )
        self.assertEqual(
            orchestration.claim_work(now=timezone.now(), skip_org_ids=[self.org.pk]), []
        )
        claims = orchestration.claim_work(now=timezone.now(), limit=20)
        self.assertEqual(len(claims), 2)
        self.assertEqual({claim.kind for claim in claims}, {"dm_delivery"})
        remote = FakeRemote([(200, echo_ack())] * 10)
        with patch("org.api_connections.dm_push.request_json", side_effect=remote):
            for claim in claims:
                chain = 0
                while claim is not None:
                    self.assertLessEqual(outbound_busy(self.org.pk, timezone.now()), 2)
                    result = orchestration.step_dm_delivery(
                        claim.run_id, fence=claim.fence, refill_remaining=49 - chain
                    )
                    claim = result.next_claim
                    chain += 1
        self.assertEqual(len(remote.requests), 10)
        self.assertEqual(OrgApiDmDelivery.objects.filter(state="applied").count(), 10)
        future.refresh_from_db()
        self.assertEqual((future.state, future.attempts), ("retry", 0))

    def test_zero_budget_and_single_use_fence(self) -> None:
        self.record(key="one")
        self.record(key="two")
        claim = orchestration.claim_work(now=timezone.now(), limit=1)[0]
        with patch(
            "org.api_connections.dm_push.request_json",
            side_effect=FakeRemote([(200, echo_ack())]),
        ):
            result = orchestration.step_dm_delivery(
                claim.run_id, fence=claim.fence, refill_remaining=0
            )
        self.assertIsNone(result.next_claim)
        self.assertEqual(
            OrgApiDmDelivery.objects.filter(state="pending", attempts=0).count(), 1
        )
        self.assertEqual(
            orchestration.step_dm_delivery(claim.run_id, fence=claim.fence).error_code,
            "stale_fence",
        )

    def test_failed_publication_lease_can_be_reclaimed(self) -> None:
        self.record(key="one")
        self.record(key="two")
        claim = orchestration.claim_work(now=timezone.now(), limit=1)[0]
        with patch(
            "org.api_connections.dm_push.request_json",
            side_effect=FakeRemote([(200, echo_ack())]),
        ):
            result = orchestration.step_dm_delivery(
                claim.run_id, fence=claim.fence, refill_remaining=1
            )
        successor = result.next_claim
        assert successor is not None
        with (
            patch.object(
                sync_client,
                "step",
                return_value={
                    "state": result.state,
                    "next": {
                        "id": str(successor.run_id),
                        "fence": str(successor.fence),
                    },
                },
            ),
            patch.object(
                tasks.org_api_sync_step,
                "apply_async",
                side_effect=RuntimeError("broker unavailable"),
            ),
            self.assertRaises(RuntimeError),
        ):
            tasks.org_api_sync_step(
                str(claim.run_id), str(claim.fence), kind="dm_delivery"
            )
        self.assertEqual(orchestration.claim_work(now=timezone.now()), [])
        reclaimed = orchestration.claim_work(now=timezone.now() + timedelta(seconds=61))
        self.assertEqual([item.run_id for item in reclaimed], [successor.run_id])
        self.assertNotEqual(reclaimed[0].fence, successor.fence)

    @override_settings(INTERNAL_SERVICE_TOKEN="dm-internal")
    def test_internal_auth_validation_and_semaphore(self) -> None:
        self.record()
        claim = orchestration.claim_work(now=timezone.now(), limit=1)[0]
        url = f"/api/internal/org-api-sync/dm-deliveries/{claim.run_id}/step/"
        client = APIClient()
        self.assertIn(client.post(url, {}, format="json").status_code, (401, 403))
        client.credentials(HTTP_X_INTERNAL_TOKEN="dm-internal")
        for budget in (-1, 50, True, "1"):
            self.assertEqual(
                client.post(
                    url,
                    {"fence": str(claim.fence), "refill_remaining": budget},
                    format="json",
                ).status_code,
                400,
            )
        with patch(
            "org.api_connections.internal_views.STEP_SLOTS.acquire", return_value=False
        ):
            self.assertEqual(
                client.post(
                    url,
                    {"fence": str(claim.fence), "refill_remaining": 1},
                    format="json",
                ).status_code,
                429,
            )
        with patch(
            "org.api_connections.dm_push.request_json",
            side_effect=FakeRemote([(200, echo_ack())]),
        ):
            response = client.post(
                url, {"fence": str(claim.fence), "refill_remaining": 0}, format="json"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["state"], "applied")

    @override_settings(INTERNAL_SERVICE_TOKEN="dm-chain")
    def test_real_worker_refill_stops_at_fiftieth_delivery(self) -> None:
        for key in ("initial", "successor", "unclaimed"):
            self.record(key=key)
        claim = orchestration.claim_work(now=timezone.now(), limit=1)[0]
        client = APIClient()
        client.credentials(HTTP_X_INTERNAL_TOKEN="dm-chain")

        def post(path: str, body: dict[str, object], *, timeout: int) -> BridgeResponse:
            self.assertEqual(timeout, 30)
            return BridgeResponse(
                client.post(f"/api/internal{path}", body, format="json")
            )

        remote = FakeRemote([(200, echo_ack())] * 2)
        with (
            patch.object(transport, "post", side_effect=post),
            patch("org.api_connections.dm_push.request_json", side_effect=remote),
            patch.object(tasks.org_api_sync_step, "apply_async") as publish,
        ):
            tasks.org_api_sync_step(
                str(claim.run_id), str(claim.fence), kind="dm_delivery", chain=48
            )
            self.assertEqual(publish.call_count, 1)
            following = publish.call_args.kwargs
            self.assertEqual(following["kwargs"], {"kind": "dm_delivery", "chain": 49})
            publish.reset_mock()
            tasks.org_api_sync_step(*following["args"], **following["kwargs"])
            publish.assert_not_called()
        self.assertEqual(len(remote.requests), 2)
        self.assertEqual(OrgApiDmDelivery.objects.filter(state="applied").count(), 2)
        self.assertEqual(
            OrgApiDmDelivery.objects.filter(state="pending", attempts=0).count(), 1
        )
        self.assertEqual(outbound_busy(self.org.pk, timezone.now()), 0)

    def test_reconcile_sweep_failure_does_not_block_dispatch(self) -> None:
        self.record()
        with patch(
            "org.api_connections.orchestration.reconcile_dm_outcomes",
            side_effect=OperationalError,
        ):
            claims = orchestration.claim_work(now=timezone.now())
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].kind, "dm_delivery")

    def test_worker_chain_boundaries_busy_and_continuation(self) -> None:
        successor = {"id": str(uuid4()), "fence": str(uuid4())}
        with (
            patch.object(sync_client, "step", return_value=None),
            patch.object(tasks.org_api_sync_step, "apply_async") as publish,
        ):
            unavailable = tasks.org_api_sync_step(
                "id", "fence", kind="dm_delivery", chain=49
            )
        self.assertEqual(unavailable["state"], "unavailable")
        publish.assert_not_called()
        for chain in (48, 49):
            with (
                patch.object(
                    sync_client,
                    "step",
                    return_value={"state": "applied", "next": successor},
                ) as step,
                patch.object(tasks.org_api_sync_step, "apply_async") as publish,
            ):
                tasks.org_api_sync_step("id", "fence", kind="dm_delivery", chain=chain)
                self.assertEqual(
                    step.call_args.kwargs, {"refill_remaining": 49 - chain}
                )
                self.assertEqual(publish.call_count, int(chain == 48))
                if chain == 48:
                    self.assertEqual(
                        publish.call_args.kwargs["kwargs"],
                        {"kind": "dm_delivery", "chain": 49},
                    )
        for reply in (
            {"busy": True},
            {
                "state": "running",
                "continuation": True,
                "fence": "new",
                "next": successor,
            },
        ):
            with (
                patch.object(sync_client, "step", return_value=reply),
                patch.object(tasks.org_api_sync_step, "apply_async") as publish,
            ):
                tasks.org_api_sync_step("id", "fence", kind="dm_delivery", chain=48)
            self.assertEqual(publish.call_args.kwargs["args"][0], "id")
            self.assertEqual(
                publish.call_args.kwargs["kwargs"], {"kind": "dm_delivery", "chain": 48}
            )
