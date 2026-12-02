import tempfile
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from common.safe_http.types import SafeHttpRawResponse
from config.tasks_org_api_sync import org_api_consent_renewal, org_api_sync_cleanup
from org.api_connections import consent_recovery
from org.api_connections.consent import consent_is_valid, grant_consent, revoke_consents
from org.api_connections.consent_challenges import (
    expire_challenges,
    request_consent,
    send_consent_challenge,
)
from org.api_connections.consent_limits import ConsentLimitError, destination_keys
from org.api_connections.consent_types import ConsentHello
from org.api_connections.lifecycle import issue_connection_key
from org.api_connections.runs import acquire_lease
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiDestinationConsent,
    OrgApiOriginSuppression,
    OrgApiPromotionAdoption,
    OrgApiSyncRun,
    OrgLog,
)
from org.models_promotion_sync import OutboxState, PromotionContactOutbox
from org.tests.test_api_connections_consent_challenge import history, make_connection
from org.tests.test_api_connections_promotion_push import (
    BASE_URL,
    PER_ORG_KEY,
    FakeAdaptorTransport,
    _PushBase,
    applied_body,
)
from org.tests.test_promotion_dispatch import _config
from tests.helpers.destination_consent import consent_connection


class ConsentRenewalTests(TestCase):
    def setUp(self) -> None:
        self.connection, self.actor = make_connection()
        self.connection.mmr_push_enabled = True
        self.connection.outbound_authorizer = self.actor
        self.connection.save(update_fields=["mmr_push_enabled", "outbound_authorizer"])
        self.now = timezone.now()
        clock = patch("django.utils.timezone.now", return_value=self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.dns = patch(
            "common.safe_http.client.public_answers", return_value=["8.8.8.8"]
        )
        self.dns.start()
        self.addCleanup(self.dns.stop)
        self.proof = consent_connection(self.connection, self.actor, ["mmr_push"])[0]

    def due(self, delta: timedelta = timedelta(days=7)) -> None:
        OrgApiDestinationConsent.objects.filter(pk=self.proof.pk).update(
            expires_at=self.now + delta
        )

    def test_renew_at_exact_boundary_with_enabled_capabilities_and_principal(
        self,
    ) -> None:
        self.due(timedelta(days=7, microseconds=1))
        self.assertEqual(consent_recovery.queue_consent_renewals(now=self.now), 0)
        self.due()
        with (
            patch(
                "org.api_connections.consent_recovery.org_api_sync_sweep.delay"
            ) as sweep,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(consent_recovery.queue_consent_renewals(now=self.now), 1)
        sweep.assert_called_once_with()
        challenge = OrgApiConsentChallenge.objects.get()
        self.assertTrue(challenge.is_renewal)
        self.assertEqual(challenge.capabilities, ["mmr_push"])
        self.assertEqual(challenge.requested_by_id, self.actor.pk)
        self.assertEqual(
            OrgApiSyncRun.objects.get(pk=challenge.pk).requester_id, self.actor.pk
        )

    def test_disabled_or_expired_or_invalid_proof_never_renews(self) -> None:
        self.due()
        for updates in (
            {"mmr_push_enabled": False},
            {"mmr_push_enabled": True, "enabled": False},
            {"enabled": True, "archived_at": self.now},
        ):
            OrgApiConnection.objects.filter(pk=self.connection.pk).update(**updates)
            self.assertEqual(consent_recovery.queue_consent_renewals(now=self.now), 0)
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(archived_at=None)
        self.due(timedelta())
        self.assertEqual(consent_recovery.queue_consent_renewals(now=self.now), 0)
        self.due()
        revoke_consents(self.connection, reason="withdrawn")
        self.assertEqual(consent_recovery.queue_consent_renewals(now=self.now), 0)

    def test_retries_daily_not_each_sweep_even_after_terminal_failure(self) -> None:
        self.due()
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)
        challenge = OrgApiConsentChallenge.objects.get()
        OrgApiConsentChallenge.objects.filter(pk=challenge.pk).update(
            state="unknown_connection"
        )
        self.clock.return_value = self.now + timedelta(hours=23, minutes=59)
        self.assertEqual(consent_recovery.queue_consent_renewals(), 0)
        self.clock.return_value = self.now + timedelta(days=1)
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)

    def test_admission_serializes_daily_retries_after_terminal_attempt(self) -> None:
        self.due()
        first = request_consent(
            self.connection,
            ["mmr_push"],
            self.actor,
            config_version=1,
            is_renewal=True,
        )
        OrgApiConsentChallenge.objects.filter(pk=first.pk).update(
            state="unknown_connection"
        )
        self.clock.return_value = self.now + timedelta(hours=1)
        with self.assertRaises(ConsentLimitError) as caught:
            request_consent(
                self.connection,
                ["mmr_push"],
                self.actor,
                config_version=1,
                is_renewal=True,
            )
        self.assertEqual(caught.exception.code, "consent_cooldown")
        self.assertEqual(caught.exception.next_allowed_at, self.now + timedelta(days=1))
        self.assertEqual(OrgApiConsentChallenge.objects.count(), 1)

    def test_renewal_hello_replaces_proof_for_thirty_days(self) -> None:
        self.due()
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)
        challenge = OrgApiConsentChallenge.objects.get()
        fence = acquire_lease(challenge.pk)
        self.assertIsNotNone(fence)
        with patch(
            "org.api_connections.consent_challenges.request_bytes",
            return_value=SafeHttpRawResponse(status=200, body=b"", retry_after=None),
        ) as sender:
            send_consent_challenge(challenge.pk, fence)
        nonce = sender.call_args.args[0].body["challenge"]
        hello = ConsentHello.model_validate(
            {
                "type": "draftforge.consent",
                "version": 1,
                "challenge": nonce,
                "connection_ref": self.connection.public_ref,
                "capabilities": ["mmr_push"],
            }
        )
        grant_consent(self.connection.tokens.get(), hello)
        proof = self.connection.destination_consents.get(revoked_at=None)
        self.assertEqual(proof.expires_at, self.now + timedelta(days=30))
        self.assertEqual(proof.challenge_id, challenge.pk)
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.revoked_reason, "superseded")
        self.assertEqual(consent_recovery.queue_consent_renewals(), 0)

    def test_only_due_live_enabled_capabilities_are_grouped(self) -> None:
        self.due()
        pull = consent_connection(self.connection, self.actor, ["mmr_pull"])[0]
        OrgApiDestinationConsent.objects.filter(pk=pull.pk).update(
            expires_at=self.now + timedelta(days=6)
        )
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)
        self.assertEqual(
            OrgApiConsentChallenge.objects.get().capabilities, ["mmr_push"]
        )

    def test_invalid_principal_does_not_prevent_other_origins_from_renewing(
        self,
    ) -> None:
        self.due()
        self.actor.is_active = False
        self.actor.save(update_fields=["is_active"])
        other, actor = make_connection(origin="https://different.test")
        OrgApiConnection.objects.filter(pk=other.pk).update(
            mmr_push_enabled=True, outbound_authorizer=actor
        )
        proof = consent_connection(other, actor, ["mmr_push"])[0]
        OrgApiDestinationConsent.objects.filter(pk=proof.pk).update(
            expires_at=self.now + timedelta(days=7)
        )
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)
        self.assertEqual(OrgApiConsentChallenge.objects.get().connection_id, other.pk)

    def test_renewal_pool_survives_first_time_budget_and_origin_opt_out(self) -> None:
        self.due()
        crowd, _ = make_connection(origin=self.connection.outbound_base_url)
        history(crowd, at=self.now - timedelta(hours=1), count=30)
        origin, _ = destination_keys(self.connection.outbound_base_url)
        OrgApiOriginSuppression.objects.create(
            kind="origin",
            key=origin,
            reason="opted_out",
            until=self.now + timedelta(days=30),
        )
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)
        self.assertTrue(consent_is_valid(self.connection, "mmr_push"))

    def test_cleanup_expires_queued_and_sending_without_resending(self) -> None:
        self.due()
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)
        challenge = OrgApiConsentChallenge.objects.get()
        self.clock.return_value = self.now + timedelta(minutes=15)
        self.assertEqual(expire_challenges(), 1)
        self.assertEqual(expire_challenges(), 0)
        challenge.refresh_from_db()
        self.assertEqual(
            (challenge.state, challenge.delivery_reason), ("expired", "not_sent")
        )
        self.clock.return_value = self.now + timedelta(days=1)
        self.assertEqual(consent_recovery.queue_consent_renewals(), 1)
        current = OrgApiConsentChallenge.objects.get(state="queued")
        OrgApiConsentChallenge.objects.filter(pk=current.pk).update(
            state="sending",
            sent_at=self.clock.return_value,
            expires_at=self.clock.return_value + timedelta(minutes=15),
        )
        self.clock.return_value += timedelta(minutes=15)
        with patch("org.api_connections.consent_challenges.request_bytes") as send:
            self.assertEqual(expire_challenges(), 1)
            fence = acquire_lease(current.pk)
            if fence:
                send_consent_challenge(current.pk, fence)
        send.assert_not_called()

    def test_internal_renewal_requires_authentication_and_empty_payload(self) -> None:
        client = APIClient()
        url = "/api/internal/org-api-sync/consent-renewal/"
        self.assertIn(client.post(url, {}, format="json").status_code, (401, 403))
        self.due()
        with override_settings(
            INTERNAL_SERVICE_TOKEN="renewal-secret",
            INTERNAL_SERVICE_ALLOWED_IPS=["127.0.0.1"],
        ):
            headers = {"HTTP_X_INTERNAL_TOKEN": "renewal-secret"}
            self.assertEqual(
                client.post(
                    url, {"capabilities": ["mmr_push"]}, format="json", **headers
                ).status_code,
                400,
            )
            response = client.post(url, {}, format="json", **headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"queued": 1})


@override_settings(PROMOTION_ADAPTOR=_config(base_url=BASE_URL))
class ConsentAttestationTests(_PushBase):
    def setUp(self) -> None:
        super().setUp()
        self.connection = self.adopt()
        revoke_consents(self.connection, reason="withdrawn")
        self.now = timezone.now()

    def attest(self) -> None:
        call_command(
            "attest_destination_consent",
            connection=self.connection.pk,
            capability="promotion_push",
            reason="Operator verified destination",
            stdout=StringIO(),
        )

    def test_command_attests_and_reconciles_without_fabricated_actor(self) -> None:
        send = self.send()
        self.dispatch()
        self.assertEqual(self.row(send).state, OutboxState.PAUSED)
        with (
            patch(
                "org.api_connections.consent_recovery.org_api_consent_reconcile.delay"
            ) as reconcile,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.attest()
        reconcile.assert_called_once_with(self.connection.pk, ["promotion_push"])
        row = OrgApiDestinationConsent.objects.get(
            connection=self.connection, revoked_at=None
        )
        self.assertEqual(row.source, "operator_attested")
        self.assertIsNone(row.token_id)
        self.assertIsNone(row.attested_by_id)
        self.assertEqual(row.attested_reason, "Operator verified destination")
        self.assertAlmostEqual(
            (row.expires_at - row.granted_at).total_seconds(), 30 * 86400
        )
        audit = OrgLog.objects.get(action="api_connection_consent_attested")
        self.assertIsNone(audit.actor_id)
        self.assertEqual(audit.details["reason"], row.attested_reason)
        consent_recovery.reconcile_consent(self.connection.pk, ["promotion_push"])
        self.dispatch(FakeAdaptorTransport([(200, applied_body)]))
        self.assertEqual(self.row(send).state, OutboxState.APPLIED)

    def test_rotation_keeps_attestation_and_dispatch(self) -> None:
        self.attest()
        issue_connection_key(
            self.connection,
            actor=self.operator,
            rotate=True,
            confirmed_operations=self.connection.operations,
        )
        self.assertTrue(consent_is_valid(self.connection, "promotion_push"))
        send = self.send()
        self.dispatch(FakeAdaptorTransport([(200, applied_body)]))
        self.assertEqual(self.row(send).state, OutboxState.APPLIED)

    def test_invalid_binding_pauses_direct_dispatch(self) -> None:
        for mutation in (
            "deployment_changed",
            "deployment_removed",
            "adoption_changed",
            "origin_changed",
        ):
            with self.subTest(mutation=mutation):
                self.attest()
                send = self.send()
                PromotionContactOutbox.objects.filter(pk=self.row(send).pk).update(
                    connection=self.connection
                )
                if mutation == "adoption_changed":
                    replacement, _ = make_connection(
                        org=self.org, actor=self.admin, origin=BASE_URL
                    )
                    OrgApiPromotionAdoption.objects.filter(
                        connection=self.connection
                    ).update(connection=replacement)
                elif mutation == "origin_changed":
                    OrgApiConnection.objects.filter(pk=self.connection.pk).update(
                        outbound_base_url="https://other.example"
                    )
                base = (
                    "" if mutation == "deployment_removed" else "https://other.example"
                )
                with override_settings(
                    PROMOTION_ADAPTOR=_config(base_url=base)
                    if mutation.startswith("deployment")
                    else _config(base_url=BASE_URL)
                ):
                    self.assertFalse(
                        consent_is_valid(self.connection, "promotion_push")
                    )
                    transport = FakeAdaptorTransport([])
                    self.dispatch(transport)
                    self.assertEqual(transport.requests, [])
                    self.assertNotEqual(self.row(send).state, OutboxState.APPLIED)
                # Restore the adopted stream for the next independent mutation.
                OrgApiConnection.objects.filter(pk=self.connection.pk).update(
                    outbound_base_url=BASE_URL
                )
                OrgApiPromotionAdoption.objects.update_or_create(
                    organization=self.org, defaults={"connection": self.connection}
                )

    def test_attestation_rejects_wrong_origin_capability_adoption_and_blank_reason(
        self,
    ) -> None:
        other, _ = make_connection(origin=BASE_URL)
        for connection, capability, reason in (
            (other, "promotion_push", "verified"),
            (self.connection, "mmr_push", "verified"),
            (self.connection, "promotion_push", "  "),
        ):
            with (
                self.subTest(capability=capability, reason=reason),
                self.assertRaises(ConsentLimitError),
            ):
                consent_recovery.attest_destination_consent(
                    connection, capability=capability, reason=reason
                )
        with (
            override_settings(
                PROMOTION_ADAPTOR=_config(base_url="https://different.example")
            ),
            self.assertRaises(CommandError),
        ):
            self.attest()
        OrgApiPromotionAdoption.objects.filter(connection=self.connection).update(
            organization=other.organization
        )
        with self.assertRaises(CommandError):
            self.attest()

    def test_explicit_actor_is_audited_and_renewal_supersedes(self) -> None:
        self.attest()
        state = consent_recovery.attest_destination_consent(
            self.connection,
            capability="promotion_push",
            reason="Reverified",
            actor=self.operator,
        )
        self.assertEqual(state.capabilities.promotion_push.source, "operator_attested")
        rows = OrgApiDestinationConsent.objects.filter(
            connection=self.connection, source="operator_attested"
        )
        self.assertEqual(rows.count(), 2)
        self.assertEqual(rows.get(revoked_at=None).attested_by_id, self.operator.pk)
        self.assertEqual(
            rows.exclude(revoked_at=None).get().revoked_reason, "superseded"
        )
        self.assertEqual(
            consent_recovery.queue_consent_renewals(
                now=timezone.now() + timedelta(days=24)
            ),
            0,
        )


class OriginSuppressionCommandTests(TestCase):
    def setUp(self) -> None:
        self.connection, self.actor = make_connection()
        consent_connection(self.connection, self.actor, ["mmr_push"])

    def test_add_list_clear_operator_block_and_never_resurrect(self) -> None:
        for key in ("https://adapter.example.com/path", "example.com"):
            with self.subTest(key=key):
                consent_connection(self.connection, self.actor, ["mmr_push"])
                call_command(
                    "org_api_origin_suppression",
                    "--add",
                    key,
                    "--days",
                    "3",
                    stdout=StringIO(),
                )
                output = StringIO()
                call_command("org_api_origin_suppression", "--list", stdout=output)
                self.assertIn("operator", output.getvalue())
                self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
                call_command(
                    "org_api_origin_suppression", "--clear", key, stdout=StringIO()
                )
                self.assertFalse(consent_is_valid(self.connection, "mmr_push"))

    def test_clear_without_intervening_validity_check_cannot_resurrect(self) -> None:
        call_command(
            "org_api_origin_suppression",
            "--add",
            "example.com",
            "--days",
            "1",
            stdout=StringIO(),
        )
        call_command(
            "org_api_origin_suppression", "--clear", "example.com", stdout=StringIO()
        )
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        self.assertEqual(
            self.connection.destination_consents.get().revoked_reason, "origin_blocked"
        )

    def test_malformed_or_nonregistrable_keys_are_rejected(self) -> None:
        for key in (
            "http://adapter.example.com",
            "bad_key.example.com",
            "adapter.example.com",
            "com",
            "bad://example.com",
        ):
            with self.subTest(key=key), self.assertRaises(CommandError):
                call_command(
                    "org_api_origin_suppression",
                    "--add",
                    key,
                    "--days",
                    "2",
                    stdout=StringIO(),
                )
        self.assertFalse(OrgApiOriginSuppression.objects.exists())

    def test_org_scoped_block_leaves_other_org_live(self) -> None:
        other, actor = make_connection()
        consent_connection(other, actor, ["mmr_push"])
        call_command(
            "org_api_origin_suppression",
            "--add",
            "example.com",
            "--days",
            "2",
            "--org",
            str(self.connection.organization_id),
            stdout=StringIO(),
        )
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        self.assertTrue(consent_is_valid(other, "mmr_push"))
        self.assertIsNone(OrgApiOriginSuppression.objects.get().created_by_id)

    def test_clear_only_removes_operator_rows_and_bad_days_are_rejected(self) -> None:
        origin, _ = destination_keys(self.connection.outbound_base_url)
        automatic = OrgApiOriginSuppression.objects.create(
            kind="origin", key=origin, reason="opted_out"
        )
        call_command("org_api_origin_suppression", "--clear", origin, stdout=StringIO())
        self.assertTrue(
            OrgApiOriginSuppression.objects.filter(pk=automatic.pk).exists()
        )
        self.assertTrue(consent_is_valid(self.connection, "mmr_push"))
        for value in ("0", "-1"):
            with self.assertRaises(CommandError):
                call_command(
                    "org_api_origin_suppression", "--add", origin, "--days", value
                )


class ConsentLightTaskTests(SimpleTestCase):
    def test_renewal_only_calls_internal_client(self) -> None:
        with patch("app.internal_client.org_api_sync.transport.post") as post:
            post.return_value.ok = True
            post.return_value.json.return_value = {"queued": 2}
            self.assertEqual(org_api_consent_renewal(), {"queued": 2})
        self.assertEqual(post.call_args.args, ("/org-api-sync/consent-renewal/", {}))
        with patch(
            "app.internal_client.org_api_sync.transport.post", return_value=None
        ):
            self.assertEqual(org_api_consent_renewal(), {"state": "unavailable"})

    def test_existing_cleanup_keeps_using_internal_api(self) -> None:
        with patch(
            "app.internal_client.org_api_sync.cleanup", return_value={"deleted": 0}
        ):
            self.assertEqual(org_api_sync_cleanup(), {"deleted": 0})


class AdoptionNoticeTests(_PushBase):
    def test_adoption_prints_paused_until_consent_notice(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".key") as fh:
            fh.write(PER_ORG_KEY)
            fh.flush()
            output = StringIO()
            call_command(
                "adopt_org_promotion_sync",
                org=self.org.pk,
                operator=self.operator.username,
                base_url=BASE_URL,
                credential_file=fh.name,
                stdout=output,
            )
        text = output.getvalue()
        self.assertIn("promotion push stays paused", text)
        self.assertIn("attest_destination_consent", text)
        self.assertNotIn(PER_ORG_KEY, text)
