import ast
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.db import connections, transaction
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from common.game import GameType
from common.safe_http.origin import canonical_origin
from common.safe_http.types import SafeHttpResponse
from config.tasks_org_api_sync import org_api_consent_reconcile
from org.api_connections import consent_recovery
from org.api_connections.authority import (
    DestinationConsentRequired,
    assert_connection_authority,
)
from org.api_connections.config import apply_config_patch
from org.api_connections.consent import revoke_consents
from org.api_connections.orchestration import (
    create_test_run,
    schedule_due_pulls,
    step_promotion,
    step_run,
)
from org.api_connections.permits import permit_for
from org.api_connections.pull import create_pull_run, step_pull
from org.api_connections.push import acquire_delivery_lease, step_mmr_delivery
from org.api_connections.recovery import (
    release_promotion_backlog,
    resume_mmr_deliveries,
    resync_mmr_deliveries,
)
from org.api_connections.runs import acquire_lease
from org.api_connections.schemas import ConnectionConfigError
from org.features import FeatureKey, set_org_feature
from org.mmr import set_org_mmr
from org.models import OrgApiConnection, OrgApiMmrDelivery, OrgUser
from org.models_promotion_sync import OutboxState, PromotionContactOutbox
from org.tests.test_api_connections_consent_challenge import make_connection
from org.tests.test_api_connections_promotion_push import (
    FakeAdaptorTransport,
    _PushBase,
    applied_body,
)
from org.tests.test_api_tokens import ApiTokenBase
from tests.helpers.destination_consent import consent_connection

ROOT = Path(__file__).resolve().parents[2]
RAW_CLIENTS = {
    "requests",
    "urllib3",
    "httpx",
    "aiohttp",
    "http.client",
    "urllib.request",
    "socket",
}


def violations(source: str, path: str) -> list[str]:
    tree = ast.parse(source)
    aliases: dict[str, str] = {}
    errors: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for name in node.names:
                aliases[name.asname or name.name.split(".")[0]] = (
                    name.name if name.asname else name.name.split(".")[0]
                )
                if (
                    path.startswith("org/")
                    and path
                    not in (
                        "org/integration/deployment_client.py",
                        "org/management/commands/sync_discord_names.py",
                    )
                    and any(
                        name.name == raw or name.name.startswith(raw + ".")
                        for raw in RAW_CLIENTS
                    )
                ):
                    errors.append("raw client")
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for name in node.names:
                full = module + "." + name.name
                aliases[name.asname or name.name] = full
                if (
                    path.startswith("org/")
                    and path
                    not in (
                        "org/integration/deployment_client.py",
                        "org/management/commands/sync_discord_names.py",
                    )
                    and any(
                        full == raw or full.startswith(raw + ".") for raw in RAW_CLIENTS
                    )
                ):
                    errors.append("raw client")

    def resolved(node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return resolved(node.value) + "." + node.attr
        return ""

    def visit(node: ast.AST, function: str = "") -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, ast.Call):
            name = resolved(node.func)
            if (
                name == "common.safe_http.permit.OutboundPermit"
                and path != "org/api_connections/permits.py"
            ):
                errors.append("permit constructor")
            if name in (
                "common.safe_http.client.request_json",
                "common.safe_http.client.request_bytes",
            ) and not any(kw.arg == "permit" for kw in node.keywords):
                errors.append("missing permit")
            for kw in node.keywords:
                if kw.arg == "require_consent" and not (
                    isinstance(kw.value, ast.Constant) and kw.value.value is True
                ):
                    if (
                        path != "org/api_connections/mmr_delivery.py"
                        or function != "enqueue_mmr_delivery"
                    ):
                        errors.append("consent bypass")
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree)
    return errors


class ConsentArchitectureTests(SimpleTestCase):
    def test_production_has_no_transport_bypass(self) -> None:
        send_sites = 0
        for file in ROOT.rglob("*.py"):
            relative = file.relative_to(ROOT)
            if "tests" in relative.parts or file.name.startswith("test_"):
                continue
            source = file.read_text()
            send_sites += sum(
                1
                for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.Call)
                and any(keyword.arg == "permit" for keyword in node.keywords)
            )
            with self.subTest(path=str(relative)):
                self.assertEqual(violations(source, relative.as_posix()), [])
        self.assertGreaterEqual(send_sites, 5)

    def test_guard_resolves_import_aliases(self) -> None:
        snippets = [
            (
                "from common.safe_http.permit import OutboundPermit as P\nP('x','org_connection',1)",
                "permit constructor",
            ),
            (
                "import common.safe_http.permit as p\np.OutboundPermit('x','org_connection',1)",
                "permit constructor",
            ),
            (
                "from common.safe_http.client import request_json as send\nsend(request)",
                "missing permit",
            ),
            (
                "import common.safe_http.client as c\nc.request_bytes(request)",
                "missing permit",
            ),
            ("from urllib import request as r", "raw client"),
            ("import http.client as h", "raw client"),
            ("def other():\n f(require_consent=False)", "consent bypass"),
        ]
        for source, error in snippets:
            self.assertIn(error, violations(source, "org/example.py"))
        self.assertEqual(
            violations("from urllib.parse import urlsplit", "org/example.py"), []
        )


class ConsentGateTests(ApiTokenBase):
    def setUp(self) -> None:
        super().setUp()
        set_org_feature(self.org, FeatureKey.PROMOTION, enabled=True, actor=self.admin)
        self.connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="Consent gate",
            enabled=True,
            mmr_push_enabled=True,
            mmr_pull_enabled=True,
            outbound_base_url="https://sync.example.test/path",
            outbound_auth="none",
            outbound_authorizer=self.admin,
        )

    def test_schedule_preserves_due_time_and_reports_pause_once(self) -> None:
        now = timezone.now()
        due = now - timedelta(minutes=1)
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            interval_minutes=15, next_due_at=due
        )
        with capture_logs() as logs:
            for _ in range(2):
                self.assertEqual(schedule_due_pulls(now=now, limit=10), 0)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.next_due_at, due)
        self.assertEqual(
            self.connection.last_error_code, "destination_consent_required"
        )
        self.assertEqual(self.connection.runs.count(), 0)
        self.assertEqual(
            sum(
                item.get("event") == "api_connection_destination_consent_required"
                for item in logs
            ),
            1,
        )
        consent_connection(self.connection, self.admin, ["mmr_pull"])
        self.assertEqual(schedule_due_pulls(now=now, limit=10), 1)

    def test_schedule_skips_oldest_paused_batch_without_starving_consented_pulls(
        self,
    ) -> None:
        now = timezone.now()
        paused_due = now - timedelta(minutes=2)
        eligible_due = now - timedelta(minutes=1)
        paused = [self.connection]
        eligible: list[OrgApiConnection] = []
        for index in range(5):
            connection = OrgApiConnection.objects.create(
                organization=self.org,
                name=f"Scheduled consent {index}",
                enabled=True,
                mmr_pull_enabled=True,
                interval_minutes=15,
                next_due_at=paused_due if index < 2 else eligible_due,
                outbound_base_url="https://sync.example.test/path",
                outbound_auth="none",
                outbound_authorizer=self.admin,
            )
            if index < 2:
                paused.append(connection)
            else:
                consent_connection(connection, self.admin, ["mmr_pull"])
                eligible.append(connection)
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            interval_minutes=15, next_due_at=paused_due
        )

        for expected in (2, 1, 0):
            self.assertEqual(schedule_due_pulls(now=now, limit=2), expected)
            for connection in paused:
                connection.refresh_from_db()
                self.assertEqual(connection.next_due_at, paused_due)
                self.assertEqual(connection.runs.count(), 0)
                self.assertEqual(
                    connection.last_error_code, "destination_consent_required"
                )
        for connection in eligible:
            connection.refresh_from_db()
            self.assertEqual(connection.next_due_at, now + timedelta(minutes=15))
            self.assertEqual(connection.runs.count(), 1)

    def test_enable_requires_capability_but_disable_and_unrelated_edits_preserve_intent(
        self,
    ) -> None:
        for capability in ("mmr_pull", "mmr_push", "promotion_push"):
            field = f"{capability}_enabled"
            with self.subTest(capability=capability):
                OrgApiConnection.objects.filter(pk=self.connection.pk).update(
                    **{field: False}
                )
                self.connection.refresh_from_db()
                with self.assertRaises(ConnectionConfigError) as caught:
                    apply_config_patch(
                        self.connection,
                        actor=self.admin,
                        patch={field: True},
                        expected_version=self.connection.config_version,
                    )
                self.assertEqual(caught.exception.code, "destination_consent_required")
                consent_connection(self.connection, self.admin, [capability])
                self.connection = apply_config_patch(
                    self.connection,
                    actor=self.admin,
                    patch={field: True},
                    expected_version=self.connection.config_version,
                )
                revoke_consents(self.connection, reason="withdrawn")
                self.connection = apply_config_patch(
                    self.connection,
                    actor=self.admin,
                    patch={"name": "Still intended"},
                    expected_version=self.connection.config_version,
                )
                self.assertTrue(getattr(self.connection, field))
                self.connection = apply_config_patch(
                    self.connection,
                    actor=self.admin,
                    patch={field: False},
                    expected_version=self.connection.config_version,
                )
                self.assertFalse(getattr(self.connection, field))

    def test_reconciliation_releases_latest_revision_only_and_rechecks_intent(
        self,
    ) -> None:
        for value in (4000, 4100):
            set_org_mmr(self.ou_alice, GameType.DOTA2, value, mark_verified=False)
        set_org_mmr(self.ou_bob, GameType.DOTA2, 3000, mark_verified=False)
        other = OrgApiMmrDelivery.objects.get(
            connection=self.connection, org_user=self.ou_bob
        )
        OrgApiMmrDelivery.objects.filter(pk=other.pk).update(
            last_reason="loop_suspected"
        )
        consent_connection(self.connection, self.admin, ["mmr_push"])
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            mmr_push_enabled=False
        )
        self.assertEqual(
            consent_recovery.reconcile_consent(self.connection.pk, ["mmr_push"])[
                "mmr_push"
            ],
            0,
        )
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            mmr_push_enabled=True
        )
        self.assertEqual(
            consent_recovery.reconcile_consent(self.connection.pk, ["mmr_pull"])[
                "mmr_push"
            ],
            0,
        )
        result = consent_recovery.reconcile_consent(self.connection.pk, ["mmr_push"])
        self.assertEqual(result["mmr_push"], 1)
        latest = OrgApiMmrDelivery.objects.get(
            connection=self.connection, state="retry"
        )
        self.assertEqual(latest.payload["entries"][0]["mmr"], 4100)
        other.refresh_from_db()
        self.assertEqual((other.state, other.last_reason), ("paused", "loop_suspected"))
        fence = acquire_delivery_lease(latest.delivery_id)
        assert fence is not None
        from_response = {"delivery_id": str(latest.delivery_id), "status": "applied"}
        with patch(
            "org.api_connections.push.request_json",
            return_value=SafeHttpResponse(
                status=200, data=from_response, bytes_received=50
            ),
        ) as send:
            step_mmr_delivery(latest.delivery_id, fence=fence)
        self.assertEqual(send.call_count, 1)
        latest.refresh_from_db()
        self.assertEqual(latest.state, "applied")
        self.assertEqual(
            consent_recovery.reconcile_consent(self.connection.pk, ["mmr_push"])[
                "mmr_push"
            ],
            0,
        )

    def test_resume_and_resync_cannot_bypass_absent_consent(self) -> None:
        set_org_mmr(self.ou_alice, GameType.DOTA2, 4000, mark_verified=False)
        for action in ("resume", "resync"):
            with (
                self.subTest(action=action),
                self.assertRaises(DestinationConsentRequired),
            ):
                if action == "resume":
                    resume_mmr_deliveries(
                        self.connection, actor=self.admin, expected_version=1
                    )
                else:
                    resync_mmr_deliveries(
                        self.connection,
                        actor=self.admin,
                        expected_version=1,
                        confirmed=True,
                    )
        self.assertEqual(
            OrgApiMmrDelivery.objects.get(connection=self.connection).attempts, 0
        )

    def test_test_runs_cancel_after_withdrawal_without_mutating_connection_error(
        self,
    ) -> None:
        for direction in ("mmr_pull", "mmr_push", "promotion_push"):
            with self.subTest(direction=direction):
                consent_connection(self.connection, self.admin, [direction])
                run = create_test_run(
                    self.connection, requester=self.admin, direction=direction
                )
                revoke_consents(self.connection, reason="withdrawn")
                fence = acquire_lease(run.pk)
                assert fence is not None
                with (
                    patch("org.api_connections.orchestration.request_json") as data,
                    patch("org.api_connections.orchestration.request_bytes") as health,
                ):
                    result = step_run(run.pk, fence=fence)
                data.assert_not_called()
                health.assert_not_called()
                self.assertEqual(
                    (result.state, result.error_code),
                    ("canceled", "destination_consent_required"),
                )
                self.connection.refresh_from_db()
                self.assertEqual(self.connection.last_error_code, "")

    def test_grant_reconciliation_is_deferred_to_internal_worker(self) -> None:
        with patch(
            "org.api_connections.consent_recovery.org_api_consent_reconcile.delay"
        ) as enqueue:
            with self.captureOnCommitCallbacks(execute=True):
                consent_recovery.schedule_consent_reconciliation(
                    self.connection.pk, ["mmr_push"]
                )
                enqueue.assert_not_called()
            enqueue.assert_called_once_with(self.connection.pk, ["mmr_push"])

    @override_settings(INTERNAL_SERVICE_TOKEN="task-seven-internal")
    def test_internal_reconciliation_auth_validation_and_real_release(self) -> None:
        set_org_mmr(self.ou_alice, GameType.DOTA2, 4000, mark_verified=False)
        consent_connection(self.connection, self.admin, ["mmr_push"])
        url = f"/api/internal/org-api-sync/connections/{self.connection.pk}/consent/reconcile/"
        body = {"capabilities": ["mmr_push"]}
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(url, body, format="json").status_code, 403)
        internal = APIClient()
        headers = {"HTTP_X_INTERNAL_TOKEN": "task-seven-internal"}
        for invalid in (
            {},
            {"capabilities": []},
            {"capabilities": ["mmr_push", "mmr_push"]},
            {"capabilities": ["other"]},
            {**body, "extra": True},
        ):
            with self.subTest(invalid=invalid):
                self.assertEqual(
                    internal.post(url, invalid, format="json", **headers).status_code,
                    400,
                )
        released = internal.post(url, body, format="json", **headers)
        self.assertEqual(released.status_code, 200, released.data)
        self.assertEqual(released.data, {"mmr_push": 1, "promotion_push": 0})
        delivery = OrgApiMmrDelivery.objects.get(connection=self.connection)
        self.assertEqual(delivery.state, "retry")

    def test_worker_uses_internal_api_not_models(self) -> None:
        with patch("app.internal_client.org_api_sync.transport.post") as post:
            post.return_value.ok = True
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"mmr_push": 1, "promotion_push": 0}
            result = org_api_consent_reconcile.run(self.connection.pk, ["mmr_push"])
        self.assertEqual(result, {"mmr_push": 1, "promotion_push": 0})
        self.assertTrue(
            post.call_args.args[0].endswith(
                f"/connections/{self.connection.pk}/consent/reconcile/"
            )
        )
        self.assertEqual(post.call_args.args[1], {"capabilities": ["mmr_push"]})

    def test_push_pending_and_retry_pause_with_wrong_capability(self) -> None:
        consent_connection(self.connection, self.admin, ["mmr_pull"])
        set_org_mmr(self.ou_alice, GameType.DOTA2, 4000, mark_verified=False)
        delivery = OrgApiMmrDelivery.objects.get(connection=self.connection)
        for state in ("pending", "retry"):
            OrgApiMmrDelivery.objects.filter(pk=delivery.pk).update(
                state=state, due_at=timezone.now()
            )
            fence = acquire_delivery_lease(delivery.delivery_id)
            assert fence is not None
            with patch("org.api_connections.push.request_json") as send:
                result = step_mmr_delivery(delivery.delivery_id, fence=fence)
            send.assert_not_called()
            self.assertEqual(
                (result.state, result.error_code),
                ("paused", "destination_consent_required"),
            )

    def test_combined_enable_and_rebind_cannot_use_old_consent(self) -> None:
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            mmr_push_enabled=False
        )
        self.connection.refresh_from_db()
        consent_connection(self.connection, self.admin, ["mmr_push"])
        with self.assertRaises(ConnectionConfigError) as caught:
            apply_config_patch(
                self.connection,
                actor=self.admin,
                patch={
                    "mmr_push_enabled": True,
                    "outbound_base_url": "https://other.example.test",
                },
                expected_version=1,
            )
        self.assertEqual(caught.exception.code, "destination_consent_required")
        self.connection.refresh_from_db()
        self.assertFalse(self.connection.mmr_push_enabled)
        self.assertEqual(self.connection.outbound_generation, 1)

    def test_testing_never_bypasses_consent(self) -> None:
        for testing in (False, True):
            with self.subTest(testing=testing):
                with self.assertRaises(DestinationConsentRequired) as caught:
                    permit_for(
                        self.connection,
                        "mmr_push",
                        requester=self.admin,
                        testing=testing,
                    )
                self.assertEqual(
                    str(caught.exception.detail["code"]), "destination_consent_required"
                )
                self.assertEqual(str(caught.exception.detail["capability"]), "mmr_push")

    def test_capability_is_bound_and_permit_uses_canonical_origin(self) -> None:
        consent_connection(self.connection, self.admin, ["mmr_push"])
        permit = permit_for(self.connection, "mmr_push")
        self.assertEqual(
            permit.origin, canonical_origin(self.connection.outbound_base_url)
        )
        self.assertEqual(permit.connection_id, self.connection.pk)
        self.assertEqual(permit.purpose, "org_connection")
        with self.assertRaises(DestinationConsentRequired):
            assert_connection_authority(self.connection, direction="mmr_pull")

    def test_unconsented_mmr_revisions_are_paused_and_coalesced(self) -> None:
        for value in (4000, 4100):
            set_org_mmr(self.ou_alice, GameType.DOTA2, value, mark_verified=False)
        rows = list(
            OrgApiMmrDelivery.objects.filter(connection=self.connection).order_by(
                "revision"
            )
        )
        self.assertEqual([row.state for row in rows], ["superseded", "paused"])
        self.assertEqual(rows[-1].last_reason, "destination_consent_required")
        self.assertEqual(rows[-1].payload["entries"][0]["mmr"], 4100)

    def test_senders_hold_without_transport_once_consent_ends(self) -> None:
        consent_connection(self.connection, self.admin, ["mmr_push", "mmr_pull"])
        set_org_mmr(self.ou_alice, GameType.DOTA2, 4200, mark_verified=False)
        delivery = OrgApiMmrDelivery.objects.get(connection=self.connection)
        self.assertEqual(delivery.state, "pending")
        run = create_pull_run(self.connection, requester=self.admin)
        revoke_consents(self.connection, reason="withdrawn")
        fence = acquire_delivery_lease(delivery.delivery_id)
        assert fence is not None
        with patch("org.api_connections.push.request_json") as send:
            step_mmr_delivery(delivery.delivery_id, fence=fence)
        send.assert_not_called()
        delivery.refresh_from_db()
        self.assertEqual(
            (delivery.state, delivery.last_reason),
            ("paused", "destination_consent_required"),
        )
        run_fence = acquire_lease(run.pk)
        assert run_fence is not None
        with patch("org.api_connections.pull.request_json") as fetch:
            result = step_pull(run.pk, fence=run_fence)
        fetch.assert_not_called()
        run.refresh_from_db()
        self.assertEqual(
            (run.state, run.error_code), ("canceled", "destination_consent_required")
        )
        self.assertEqual(result.error_code, "destination_consent_required")
        with self.assertRaises(DestinationConsentRequired):
            create_pull_run(self.connection, requester=self.admin)
        self.connection.refresh_from_db()
        self.assertEqual(
            self.connection.last_error_code, "destination_consent_required"
        )


class PromotionConsentGateTests(_PushBase):
    def test_org_sync_promotion_reports_consent_pause_without_sending(self) -> None:
        send = self.send()
        connection = self.adopt()
        revoke_consents(connection, reason="withdrawn")
        with patch("org.integration.adaptor_client.request_bytes") as transport:
            result = step_promotion()
        transport.assert_not_called()
        self.assertEqual(
            (result.state, result.error_code),
            ("paused", "destination_consent_required"),
        )
        self.assertEqual(
            (self.row(send).state, self.row(send).attempts), (OutboxState.PAUSED, 0)
        )

    def test_dispatch_resume_cannot_discard_consent_pause_for_disabled_intent(
        self,
    ) -> None:
        send = self.send()
        connection = self.adopt()
        revoke_consents(connection, reason="withdrawn")
        self.dispatch()
        OrgApiConnection.objects.filter(pk=connection.pk).update(
            promotion_push_enabled=False
        )
        self.dispatch(resume_paused=True)
        row = self.row(send)
        self.assertEqual(
            (row.state, row.last_reason, row.attempts),
            (OutboxState.PAUSED, "destination_consent_required", 0),
        )

    def test_direct_dispatch_pauses_before_claim_or_capacity(self) -> None:
        send = self.send()
        connection = self.adopt()
        revoke_consents(connection, reason="withdrawn")
        with patch(
            "org.integration.dispatch.outbound_busy", return_value=0
        ) as capacity:
            report = self.dispatch()
        capacity.assert_not_called()
        row = self.row(send)
        self.assertEqual(
            (row.state, row.last_reason, row.attempts),
            (OutboxState.PAUSED, "destination_consent_required", 0),
        )
        self.assertEqual(row.connection_id, connection.pk)
        self.assertIsNone(row.lease_token)
        self.assertEqual(report.leased, 0)
        consent_connection(connection, self.admin, ["mmr_push"])
        self.assertEqual(
            consent_recovery.reconcile_consent(connection.pk, ["promotion_push"])[
                "promotion_push"
            ],
            0,
        )
        consent_connection(connection, self.admin, ["promotion_push"])
        self.assertEqual(
            consent_recovery.reconcile_consent(connection.pk, ["promotion_push"])[
                "promotion_push"
            ],
            1,
        )
        self.dispatch(FakeAdaptorTransport([(200, applied_body)]))
        self.assertEqual(self.row(send).state, OutboxState.APPLIED)

    def test_reconciliation_preserves_disabled_intent_backlog_and_other_pauses(
        self,
    ) -> None:
        send = self.send()
        connection = self.adopt()
        row = self.row(send)
        PromotionContactOutbox.objects.filter(pk=row.pk).update(
            connection=connection,
            state=OutboxState.PAUSED,
            last_reason="destination_consent_required",
        )
        for updates in (
            {"promotion_push_enabled": False},
            {"enabled": False},
            {"enabled": True, "promotion_push_enabled": True},
        ):
            OrgApiConnection.objects.filter(pk=connection.pk).update(**updates)
            if updates.get("promotion_push_enabled") is True:
                PromotionContactOutbox.objects.filter(pk=row.pk).update(
                    last_reason="auth_failed"
                )
            self.assertEqual(
                consent_recovery.reconcile_consent(connection.pk, ["promotion_push"])[
                    "promotion_push"
                ],
                0,
            )
        PromotionContactOutbox.objects.filter(pk=row.pk).update(
            state=OutboxState.BACKLOG_HELD, last_reason=""
        )
        self.assertEqual(
            consent_recovery.reconcile_consent(connection.pk, ["promotion_push"])[
                "promotion_push"
            ],
            0,
        )
        revoke_consents(connection, reason="withdrawn")
        with self.assertRaises(DestinationConsentRequired):
            release_promotion_backlog(connection, actor=self.admin, confirmed_count=1)
        self.assertEqual(self.row(send).state, OutboxState.BACKLOG_HELD)


class ConsentReconciliationOrderingTests(TransactionTestCase):
    def test_disable_committing_before_reconciliation_lock_prevents_release(
        self,
    ) -> None:
        connection, actor = make_connection()
        OrgApiConnection.objects.filter(pk=connection.pk).update(
            enabled=True, mmr_push_enabled=True, outbound_authorizer=actor
        )
        connection.refresh_from_db()
        member = OrgUser.objects.create(
            organization=connection.organization, user=actor
        )
        set_org_mmr(member, GameType.DOTA2, 4100, mark_verified=False)
        consent_connection(connection, actor, ["mmr_push"])
        locked = threading.Event()
        reconciling = threading.Event()

        def disable() -> None:
            try:
                with transaction.atomic():
                    current = OrgApiConnection.objects.select_for_update().get(
                        pk=connection.pk
                    )
                    apply_config_patch(
                        current,
                        actor=actor,
                        patch={"mmr_push_enabled": False},
                        expected_version=current.config_version,
                    )
                    locked.set()
                    if not reconciling.wait(timeout=10):
                        raise AssertionError("reconciliation did not start")
            finally:
                connections.close_all()

        def reconcile() -> dict[str, int]:
            try:
                if not locked.wait(timeout=10):
                    raise AssertionError("disable did not obtain its lock")
                reconciling.set()
                return consent_recovery.reconcile_consent(connection.pk, ["mmr_push"])
            finally:
                connections.close_all()

        with patch("org.api_connections.consent_recovery.org_api_sync_sweep.delay"):
            with ThreadPoolExecutor(max_workers=2) as pool:
                disabled = pool.submit(disable)
                released = pool.submit(reconcile)
                disabled.result(timeout=30)
                self.assertEqual(released.result(timeout=30)["mmr_push"], 0)
        delivery = OrgApiMmrDelivery.objects.get(connection=connection)
        self.assertEqual(
            (delivery.state, delivery.last_reason),
            ("paused", "destination_consent_required"),
        )
