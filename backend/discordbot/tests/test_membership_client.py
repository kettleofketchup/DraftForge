import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest import TestCase as UnitTestCase
from unittest.mock import Mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot import membership_schemas as schemas
from discordbot.internal_client.membership_sync import (
    MembershipSyncClient,
    MembershipTransportError,
)
from discordbot.membership_fetch import roster_digest
from org.discord_sync import config
from org.models import (
    Organization,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipSync,
    OrgUser,
)


class ClientImportTests(UnitTestCase):
    def test_client_module_loads_no_models(self) -> None:
        backend = str(Path(__file__).resolve().parents[2])
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; import discordbot.internal_client.membership_sync; from django.apps import apps; assert not apps.ready; assert not any(n in ('app.models', 'org.models', 'user.models', 'discordbot.models', 'events.models') for n in sys.modules)",
            ],
            cwd=backend,
            env={**os.environ, "PYTHONPATH": backend},
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class DjangoTransport:
    def __init__(self, client: APIClient) -> None:
        self.client = client

    def post(self, path: str, data: dict[str, Any]) -> Any:
        return self.client.post("/api/internal" + path, data, format="json")

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self.client.get("/api/internal" + path, params or {})


@override_settings(
    INTERNAL_SERVICE_TOKEN="membership-test", INTERNAL_SERVICE_ALLOWED_IPS=["127.0.0.1"]
)
class ClientRoundTripTests(TestCase):
    def test_client_round_trip(self) -> None:
        http = APIClient()
        http.credentials(HTTP_X_INTERNAL_TOKEN="membership-test")
        client = MembershipSyncClient(DjangoTransport(http))
        self.assertEqual(client.targets().targets, [])
        source = client.claim_source(
            schemas.SourceClaimRequest(
                guild_id="900000000000000070", producer_id="roundtrip"
            )
        )
        self.assertTrue(source.owner_token)
        self.assertTrue(
            client.heartbeat_source(
                schemas.SourceHeartbeatRequest(
                    guild_id="900000000000000070",
                    epoch=source.epoch,
                    owner_token=source.owner_token,
                    available=True,
                )
            ).accepted
        )
        with self.assertRaises(MembershipTransportError) as error:
            client.claim_source(
                schemas.SourceClaimRequest(
                    guild_id="900000000000000070", producer_id="conflict"
                )
            )
        self.assertEqual(
            (error.exception.status, error.exception.code), (409, "source_owned")
        )
        http.credentials()
        with self.assertRaises(MembershipTransportError) as error:
            client.targets()
        self.assertEqual(error.exception.status, 403)

    def test_client_full_run_round_trip(self) -> None:
        guild = "900000000000000070"
        bot = "900000000000000071"
        member = schemas.DiscordMemberPayload(
            discord_id="900000000000000072", username="roundtrip-member", bot=False
        )
        owner = CustomUser.objects.create(username="roundtrip-owner")
        org = Organization.objects.create(
            name="Roundtrip", owner=owner, discord_server_id=guild
        )
        config.set_enabled(org, enabled=True, expected_generation=0, actor=owner)
        http = APIClient()
        http.credentials(HTTP_X_INTERNAL_TOKEN="membership-test")
        client = MembershipSyncClient(DjangoTransport(http))
        source = client.claim_source(
            schemas.SourceClaimRequest(guild_id=guild, producer_id="roundtrip")
        )
        self.assertEqual(client.targets().targets[0].org_id, org.pk)
        handle = client.claim_due(schemas.ClaimRunsRequest(guild_id=guild)).runs[0]
        lease = schemas.RunLeaseRequest(lease_token=handle.lease_token)
        self.assertGreater(
            client.renew(handle.run_id, lease).lease_expires_at, handle.lease_expires_at
        )
        self.assertTrue(client.release(handle.run_id, lease).accepted)
        handle = client.claim_due(schemas.ClaimRunsRequest(guild_id=guild)).runs[0]
        lease = schemas.RunLeaseRequest(lease_token=handle.lease_token)
        self.assertEqual(
            client.stage_page(
                handle.run_id,
                schemas.StagePageRequest(
                    lease_token=handle.lease_token, page_index=0, members=[member]
                ),
            ).status,
            "stored",
        )
        self.assertEqual(
            client.finalize(
                handle.run_id,
                schemas.FinalizeRequest(
                    lease_token=handle.lease_token,
                    page_count=1,
                    raw_count=2,
                    human_count=1,
                    digest=roster_digest([member]),
                    bot_id=bot,
                ),
            ).status,
            "ready",
        )
        for _ in range(10):
            if client.advance(handle.run_id, lease).phase == "checking":
                break
        else:
            self.fail("Client run never reached checking")
        claimed = client.claim_checks(
            schemas.ClaimChecksRequest(
                scope="run", run_id=handle.run_id, lease_token=handle.lease_token
            )
        )
        self.assertEqual(claimed.checks, [])
        self.assertTrue(client.finish(handle.run_id, lease).accepted)
        self.assertTrue(
            OrgUser.objects.get(
                organization=org, user__discordId=member.discord_id
            ).is_active
        )
        hint = client.hint(
            schemas.HintRequest(
                guild_id=guild,
                epoch=source.epoch,
                owner_token=source.owner_token,
                discord_id=member.discord_id,
                kind="member_changed",
                delivery_id="client-delivery",
            )
        )
        self.assertEqual(hint.checks[0].org_id, org.pk)
        check = client.claim_checks(schemas.ClaimChecksRequest(scope="pending")).checks[
            0
        ]
        counts = client.results(
            schemas.CheckResultsRequest(
                access_proof=schemas.AccessProofPayload(
                    bot_id=bot, guild_id=guild, checked_at=timezone.now()
                ),
                results=[schemas.CheckResultPayload(token=check.token, state="absent")],
            )
        )
        self.assertEqual(counts.applied, 1)
        self.assertFalse(
            OrgUser.objects.get(
                organization=org, user__discordId=member.discord_id
            ).is_active
        )
        self.assertEqual(client.sweep().expired, 0)
        OrgDiscordMembershipSync.objects.filter(organization=org).update(
            next_reconcile_at=timezone.now()
        )
        failed = client.claim_due(schemas.ClaimRunsRequest(guild_id=guild)).runs[0]
        self.assertTrue(
            client.fail(
                failed.run_id,
                schemas.FailRunRequest(
                    lease_token=failed.lease_token, error_code="fetch_failed"
                ),
            ).accepted
        )
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=failed.run_id).state, "failed"
        )


class ClientFailureTests(UnitTestCase):
    def test_unavailable_and_invalid_responses_fail_closed(self) -> None:
        for response, status, code in [
            (None, None, "unavailable"),
            (
                Mock(status_code=200, json=Mock(return_value={"targets": "invalid"})),
                200,
                "invalid_response",
            ),
            (
                Mock(status_code=503, json=Mock(side_effect=ValueError)),
                503,
                "invalid_response",
            ),
            (
                Mock(status_code=409, json=Mock(return_value={"code": "source_owned"})),
                409,
                "source_owned",
            ),
        ]:
            with self.subTest(status=status, code=code):
                transport = Mock(get=Mock(return_value=response))
                with self.assertRaises(MembershipTransportError) as error:
                    MembershipSyncClient(transport).targets()
                self.assertEqual(
                    (error.exception.status, error.exception.code), (status, code)
                )
