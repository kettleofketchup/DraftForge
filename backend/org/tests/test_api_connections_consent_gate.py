import ast
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from common.game import GameType
from common.safe_http.origin import canonical_origin
from org.api_connections.authority import (
    DestinationConsentRequired,
    assert_connection_authority,
)
from org.api_connections.consent import revoke_consents
from org.api_connections.permits import permit_for
from org.api_connections.pull import create_pull_run, step_pull
from org.api_connections.push import acquire_delivery_lease, step_mmr_delivery
from org.api_connections.runs import acquire_lease
from org.mmr import set_org_mmr
from org.models import OrgApiConnection, OrgApiMmrDelivery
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
