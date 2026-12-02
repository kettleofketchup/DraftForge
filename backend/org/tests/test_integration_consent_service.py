import hashlib
import json
import time
from datetime import timedelta
from unittest.mock import patch

from django.db import connection
from django.test import (
    SimpleTestCase,
    TestCase,
    TransactionTestCase,
    override_settings,
)
from django.utils import timezone
from pydantic import TypeAdapter, ValidationError

from common.safe_http.origin import canonical_origin
from common.safe_http.permit import CHALLENGE_PATH, OutboundPermit, check_permit
from common.safe_http.tls import SafeHttpError
from common.safe_http.types import SafeHttpRawResponse, SafeHttpRequest
from org.api_connections import consent, consent_challenges
from org.api_connections.consent_limits import ConsentLimitError, destination_keys
from org.api_connections.consent_types import (
    ConsentChallengePayload,
    ConsentHello,
    ConsentMessage,
)
from org.api_connections.orchestration import step_run
from org.api_connections.runs import acquire_lease
from org.features import FeatureKey, set_org_feature
from org.models import (
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiDestinationConsent,
    OrgApiOriginSuppression,
    OrgApiSyncRun,
    OrgLog,
)
from org.tests.test_api_connections_consent_challenge import make_connection
from tests.data.org_api_connections import FAKE_ORIGINS
from tests.helpers.org_api_connections_transport import (
    fake_calls,
    fake_consent_challenge,
    install_fake_transport,
    uninstall_fake_transport,
)

NONCE = "dfc_" + "n" * 43


class ConsentMessageTests(SimpleTestCase):
    def test_discriminated_messages_are_strict(self) -> None:
        body = {
            "type": "draftforge.consent",
            "version": 1,
            "challenge": NONCE,
            "connection_ref": "dfconn_" + "a" * 16,
            "capabilities": ["mmr_push"],
        }
        adapter = TypeAdapter(ConsentMessage)
        self.assertIsInstance(adapter.validate_python(body), ConsentHello)
        for override in (
            {"version": True},
            {"version": "1"},
            {"version": 2},
            {"capabilities": []},
            {"capabilities": ["mmr_push", "mmr_push"]},
            {"challenge": "short"},
            {"callback_url": "https://elsewhere.test"},
            {"connection_ref": "1"},
            {"type": "unknown"},
        ):
            with self.subTest(override=override), self.assertRaises(ValidationError):
                adapter.validate_python(body | override)
        self.assertEqual(
            adapter.validate_python(
                {
                    "type": "draftforge.consent_withdraw",
                    "version": 1,
                    "capabilities": ["mmr_pull"],
                }
            ).capabilities,
            ["mmr_pull"],
        )


class ConsentServiceTests(TestCase):
    def setUp(self) -> None:
        self.row, self.actor = make_connection()
        self.token = self.row.tokens.get()
        self.now = timezone.now()
        self.clock = patch("django.utils.timezone.now", return_value=self.now)
        self.clock_mock = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.origin, self.domain = destination_keys(self.row.outbound_base_url)
        self.challenge = OrgApiConsentChallenge.objects.create(
            connection=self.row,
            organization=self.row.organization,
            origin=self.origin,
            registrable_domain=self.domain,
            capabilities=["mmr_push", "mmr_pull"],
            outbound_auth=self.row.outbound_auth,
            outbound_generation=self.row.outbound_generation,
            key_version=self.row.key_version,
            nonce_hash=hashlib.sha256(NONCE.encode()).hexdigest(),
            state="sending",
            sent_at=self.now,
            expires_at=self.now + timedelta(minutes=15),
        )

    def hello(self, **changes: object) -> ConsentHello:
        return ConsentHello.model_validate(
            {
                "type": "draftforge.consent",
                "version": 1,
                "challenge": NONCE,
                "connection_ref": self.row.public_ref,
                "capabilities": ["mmr_push"],
            }
            | changes
        )

    def refused(self, code: str, **changes: object) -> None:
        with self.assertRaises(ConsentLimitError) as caught:
            consent.grant_consent(self.token, self.hello(**changes))
        self.assertEqual(caught.exception.code, code)

    def test_grants_subset_with_thirty_day_provenance_and_no_operation_grant(
        self,
    ) -> None:
        self.token.operations = []
        self.token.save(update_fields=["operations"])
        with (
            patch(
                "org.api_connections.consent_recovery.org_api_consent_reconcile.delay"
            ) as schedule,
            self.captureOnCommitCallbacks(execute=True),
        ):
            state = consent.grant_consent(self.token, self.hello())
        self.assertEqual(state.capabilities.mmr_push.state, "granted")
        self.assertNotEqual(state.capabilities.mmr_pull.state, "granted")
        granted = OrgApiDestinationConsent.objects.get()
        self.assertEqual(granted.expires_at, self.now + timedelta(days=30))
        self.assertEqual(granted.token_id, self.token.pk)
        self.assertEqual(granted.token_prefix, self.token.prefix)
        self.assertEqual(granted.challenge_id, self.challenge.pk)
        self.assertEqual(granted.origin, self.origin)
        self.assertEqual(granted.outbound_generation, self.row.outbound_generation)
        self.assertEqual(granted.key_version, self.row.key_version)
        self.assertEqual(granted.source, "destination")
        self.assertTrue(
            OrgLog.objects.filter(action="api_connection_consent_granted").exists()
        )
        schedule.assert_called_once_with(self.row.pk, ["mmr_push"])
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.state, "consumed")
        self.refused("consent_challenge_invalid")
        self.assertEqual(OrgApiDestinationConsent.objects.count(), 1)

    def test_undelivered_proof_can_still_be_consumed_and_resets_streak(self) -> None:
        self.challenge.state = "undelivered"
        self.challenge.save(update_fields=["state"])
        OrgApiConsentOriginBudget.objects.create(
            key=self.origin,
            kind="origin",
            unanswered_by_org={str(self.row.organization_id): 2},
        )
        consent.grant_consent(self.token, self.hello())
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.state, "consumed")
        self.assertEqual(
            OrgApiConsentOriginBudget.objects.get(key=self.origin).unanswered_by_org[
                str(self.row.organization_id)
            ],
            0,
        )

    def test_wrong_nonce_burns_after_five_persisted_failures(self) -> None:
        for attempt in range(5):
            self.refused(
                "consent_challenge_exhausted"
                if attempt == 4
                else "consent_challenge_invalid",
                challenge="dfc_" + "x" * 43,
            )
            self.challenge.refresh_from_db()
            self.assertEqual(self.challenge.failed_attempts, attempt + 1)
        self.assertEqual(self.challenge.state, "exhausted")
        self.refused("consent_challenge_invalid")

    def test_disallowed_states_and_expiry_do_not_grant(self) -> None:
        for state in (
            "queued",
            "unknown_connection",
            "opted_out",
            "expired",
            "exhausted",
            "consumed",
        ):
            self.challenge.state = state
            self.challenge.failed_attempts = 0
            self.challenge.save(update_fields=["state", "failed_attempts"])
            with self.subTest(state=state):
                self.refused("consent_challenge_invalid")
        self.challenge.state = "delivered"
        self.challenge.expires_at = self.now
        self.challenge.save(update_fields=["state", "expires_at"])
        self.refused("consent_challenge_invalid")
        self.assertFalse(OrgApiDestinationConsent.objects.exists())

    def test_failed_hellos_preserve_already_accounted_outcomes(self) -> None:
        for state in ("undelivered", "unknown_connection", "opted_out", "expired"):
            with self.subTest(state=state):
                self.challenge.state = state
                self.challenge.failed_attempts = 0
                self.challenge.save(update_fields=["state", "failed_attempts"])
                for _ in range(6):
                    self.refused(
                        "consent_challenge_invalid", challenge="dfc_" + "x" * 43
                    )
                self.challenge.refresh_from_db()
                self.assertEqual(self.challenge.state, state)

    def test_cross_connection_nonce_and_reference_are_rejected(self) -> None:
        other, _ = make_connection(origin="https://another.example.net")
        with self.assertRaises(ConsentLimitError) as caught:
            consent.grant_consent(other.tokens.get(), self.hello())
        self.assertEqual(caught.exception.code, "consent_challenge_invalid")
        self.refused("consent_challenge_invalid", connection_ref=other.public_ref)

    def test_snapshot_changes_are_stale_even_if_proof_matches(self) -> None:
        changes = {
            "outbound_base_url": "https://other.example.net",
            "outbound_auth": "bearer",
            "outbound_generation": 2,
            "key_version": 2,
        }
        for field, value in changes.items():
            previous = getattr(self.row, field)
            setattr(self.row, field, value)
            self.row.save(update_fields=[field])
            with self.subTest(field=field):
                self.refused("consent_challenge_stale")
            setattr(self.row, field, previous)
            self.row.save(update_fields=[field])

    def test_capability_subset_and_feature_are_checked(self) -> None:
        self.refused("capability_not_requested", capabilities=["promotion_push"])
        set_org_feature(
            self.row.organization, FeatureKey.MMR_SYNC, enabled=False, actor=None
        )
        self.refused("feature_not_enabled")
        self.assertFalse(OrgApiDestinationConsent.objects.exists())

    def test_operator_block_and_dead_token_fail_closed(self) -> None:
        OrgApiOriginSuppression.objects.create(
            key=self.origin, kind="origin", reason="operator"
        )
        self.refused("consent_origin_blocked")
        OrgApiOriginSuppression.objects.all().delete()
        self.token.revoked_at = self.now
        self.token.save(update_fields=["revoked_at"])
        self.refused("consent_requires_connection_key")

    def test_withdraw_only_listed_capabilities_and_keep_provenance(self) -> None:
        consent.grant_consent(
            self.token, self.hello(capabilities=["mmr_push", "mmr_pull"])
        )
        state = consent.withdraw_consent(self.token, ["mmr_push"])
        self.assertEqual(state.capabilities.mmr_push.reason, "withdrawn")
        self.assertEqual(state.capabilities.mmr_pull.state, "granted")
        self.assertEqual(OrgApiDestinationConsent.objects.count(), 2)


class ConsentDeliveryTests(TransactionTestCase):
    def setUp(self) -> None:
        self.row, self.actor = make_connection(
            origin="https://adapter.example.com/ignored/path"
        )
        self.row.outbound_auth = "bearer"
        self.row.outbound_credential_ciphertext = "never-open-this"
        self.row.save(update_fields=["outbound_auth", "outbound_credential_ciphertext"])
        self.token = self.row.tokens.get()
        self.now = timezone.now()
        self.clock = patch("django.utils.timezone.now", return_value=self.now)
        self.clock_mock = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.dns = patch(
            "common.safe_http.client.public_answers", return_value=["8.8.8.8"]
        )
        self.dns.start()
        self.addCleanup(self.dns.stop)
        self.run = consent_challenges.request_consent(
            self.row, ["mmr_push"], self.actor, config_version=1
        )
        self.fence = acquire_lease(self.run.pk)
        self.assertIsNotNone(self.fence)
        self.challenge = OrgApiConsentChallenge.objects.get(pk=self.run.pk)

    def send(self, handler: object) -> object:
        with patch(
            "org.api_connections.consent_challenges.request_bytes", side_effect=handler
        ):
            return step_run(self.run.pk, fence=self.fence)

    def answer(self, status: int = 204, *, inline: bool = False) -> object:
        def handle(
            request: SafeHttpRequest, *, permit: object, deadline: float, max_bytes: int
        ) -> SafeHttpRawResponse:
            self.assertFalse(connection.in_atomic_block)
            self.challenge.refresh_from_db()
            self.assertEqual(self.challenge.state, "sending")
            self.assertEqual(self.challenge.sent_at, self.now)
            self.assertEqual(
                self.challenge.expires_at, self.now + timedelta(minutes=15)
            )
            self.assertEqual(
                request.url,
                "https://adapter.example.com:443/.well-known/draftforge/consent",
            )
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.auth, "none")
            self.assertIsNone(request.credential)
            self.assertEqual(request.query, {})
            self.assertEqual(max_bytes, 4096)
            self.assertTrue(4 < deadline - time.monotonic() <= 5)
            check_permit(permit, request.url)
            self.assertEqual(permit.purpose, "consent_challenge")
            payload = ConsentChallengePayload.model_validate(request.body)
            self.assertEqual(
                set(request.body),
                {
                    "type",
                    "version",
                    "challenge",
                    "connection_ref",
                    "organization_id",
                    "capabilities",
                    "expires_at",
                },
            )
            self.assertEqual(payload.type, "draftforge.consent_challenge")
            self.assertEqual(payload.version, 1)
            self.assertEqual(payload.organization_id, self.row.organization_id)
            self.assertEqual(payload.connection_ref, self.row.public_ref)
            self.assertEqual(payload.capabilities, ["mmr_push"])
            self.assertEqual(
                hashlib.sha256(payload.challenge.encode()).hexdigest(),
                self.challenge.nonce_hash,
            )
            self.nonce = payload.challenge
            if inline:
                consent.grant_consent(
                    self.token,
                    ConsentHello.model_validate(
                        {
                            "type": "draftforge.consent",
                            "version": 1,
                            "challenge": self.nonce,
                            "connection_ref": self.row.public_ref,
                            "capabilities": ["mmr_push"],
                        }
                    ),
                )
            return SafeHttpRawResponse(
                status=status, body=b"untrusted body and secret", retry_after=None
            )

        return handle

    def test_inline_hello_during_post_is_not_overwritten_or_leaked(self) -> None:
        with (
            patch(
                "org.api_connections.consent_recovery.org_api_consent_reconcile.delay"
            ),
            patch("org.api_connections.consent_challenges.log") as logs,
        ):
            result = self.send(self.answer(inline=True))
        self.assertEqual(result.state, "succeeded")
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.state, "consumed")
        self.assertEqual(self.run.connection.destination_consents.count(), 1)
        self.run.refresh_from_db()
        for serialized in (
            json.dumps(list(OrgApiConsentChallenge.objects.values()), default=str),
            json.dumps(list(OrgApiSyncRun.objects.values()), default=str),
            json.dumps(list(OrgLog.objects.values()), default=str),
            consent.consent_state(self.row).model_dump_json(),
            repr(logs.mock_calls),
        ):
            self.assertNotIn(self.nonce, serialized)
            self.assertNotIn("untrusted body", serialized)
        self.assertEqual(self.run.request_count, 1)
        self.assertFalse(result.continuation)
        second = step_run(self.run.pk, fence=self.fence)
        self.assertEqual(second.error_code, "stale_fence")

    def test_immediate_post_2xx_hello(self) -> None:
        self.send(self.answer())
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.state, "delivered")
        state = consent.grant_consent(
            self.token,
            ConsentHello.model_validate(
                {
                    "type": "draftforge.consent",
                    "version": 1,
                    "challenge": self.nonce,
                    "connection_ref": self.row.public_ref,
                    "capabilities": ["mmr_push"],
                }
            ),
        )
        self.assertEqual(state.capabilities.mmr_push.state, "granted")

    def exhaust_proof(self) -> None:
        for _ in range(5):
            with self.assertRaises(ConsentLimitError):
                consent.grant_consent(
                    self.token,
                    ConsentHello.model_validate(
                        {
                            "type": "draftforge.consent",
                            "version": 1,
                            "challenge": NONCE,
                            "connection_ref": self.row.public_ref,
                            "capabilities": ["mmr_push"],
                        }
                    ),
                )

    def test_exhaustion_during_delivery_preserves_outcome(self) -> None:
        for status, expected in (
            (410, "opted_out"),
            (404, "unknown_connection"),
            (204, "delivered"),
            (None, "undelivered"),
        ):
            with self.subTest(status=status):
                OrgApiConsentChallenge.objects.filter(pk=self.run.pk).update(
                    state="queued", failed_attempts=0, sent_at=None, expires_at=None
                )
                OrgApiSyncRun.objects.filter(pk=self.run.pk).update(
                    state="queued",
                    request_count=0,
                    lease_token=None,
                    lease_expires_at=None,
                )
                self.fence = acquire_lease(self.run.pk)
                answer = self.answer(status or 204)

                def handle(
                    request: SafeHttpRequest,
                    *,
                    permit: object,
                    deadline: float,
                    max_bytes: int,
                ) -> SafeHttpRawResponse:
                    response = answer(
                        request, permit=permit, deadline=deadline, max_bytes=max_bytes
                    )
                    self.exhaust_proof()
                    if status is None:
                        raise SafeHttpError("deadline_exceeded")
                    return response

                self.send(handle)
                self.challenge.refresh_from_db()
                self.assertEqual(self.challenge.state, expected)
                if status == 410:
                    self.assertEqual(
                        OrgApiOriginSuppression.objects.get(reason="opted_out").until,
                        self.now + timedelta(days=30),
                    )
                if status == 204:
                    with self.assertRaises(ConsentLimitError):
                        consent.grant_consent(
                            self.token,
                            ConsentHello.model_validate(
                                {
                                    "type": "draftforge.consent",
                                    "version": 1,
                                    "challenge": self.nonce,
                                    "connection_ref": self.row.public_ref,
                                    "capabilities": ["mmr_push"],
                                }
                            ),
                        )
                OrgApiOriginSuppression.objects.all().delete()

    def test_repeated_exhaustion_after_delivery_still_suppresses_unanswered(
        self,
    ) -> None:
        for attempt in range(5):
            self.send(self.answer())
            self.exhaust_proof()
            deadline = self.now + timedelta(minutes=15)
            self.assertEqual(consent_challenges.expire_challenges(now=deadline), 1)
            self.assertEqual(consent_challenges.expire_challenges(now=deadline), 0)
            for budget in OrgApiConsentOriginBudget.objects.all():
                self.assertEqual(
                    budget.unanswered_by_org[str(self.row.organization_id)],
                    (attempt + 1) % 5,
                )
            if attempt < 4:
                self.now = deadline
                self.clock_mock.return_value = self.now
                self.run = consent_challenges.request_consent(
                    self.row, ["mmr_push"], self.actor, config_version=1
                )
                self.fence = acquire_lease(self.run.pk)
                self.challenge = OrgApiConsentChallenge.objects.get(pk=self.run.pk)
        self.assertEqual(
            OrgApiOriginSuppression.objects.filter(
                reason="unanswered",
                org=self.row.organization,
                until=deadline + timedelta(days=7),
            ).count(),
            2,
        )
        with self.assertRaises(ConsentLimitError) as caught:
            consent_challenges.request_consent(
                self.row, ["mmr_push"], self.actor, config_version=1
            )
        self.assertEqual(caught.exception.code, "consent_origin_suppressed")

    def test_exhausting_undelivered_proof_does_not_double_count_expiry(self) -> None:
        self.send(self.answer(500))
        self.exhaust_proof()
        consent_challenges.expire_challenges(now=self.now + timedelta(minutes=15))
        for budget in OrgApiConsentOriginBudget.objects.all():
            self.assertEqual(budget.unanswered_by_org[str(self.row.organization_id)], 1)

    def test_statuses_are_coarse_and_never_retry(self) -> None:
        for status, state in (
            (401, "unknown_connection"),
            (403, "unknown_connection"),
            (404, "unknown_connection"),
            (410, "opted_out"),
            (302, "undelivered"),
            (500, "undelivered"),
        ):
            with self.subTest(status=status):
                OrgApiConsentChallenge.objects.filter(pk=self.run.pk).update(
                    state="queued", nonce_hash="", sent_at=None, expires_at=None
                )
                OrgApiSyncRun.objects.filter(pk=self.run.pk).update(
                    state="queued",
                    request_count=0,
                    lease_token=None,
                    lease_expires_at=None,
                )
                self.fence = acquire_lease(self.run.pk)
                self.send(self.answer(status))
                self.challenge.refresh_from_db()
                self.assertEqual(self.challenge.state, state)
                self.assertNotIn("untrusted", self.challenge.delivery_reason)
                OrgApiOriginSuppression.objects.all().delete()

    def test_timeout_makes_one_attempt_and_cleanup_never_retries(self) -> None:
        with patch(
            "org.api_connections.consent_challenges.request_bytes",
            side_effect=SafeHttpError("deadline_exceeded"),
        ) as transport:
            result = step_run(self.run.pk, fence=self.fence)
        self.assertFalse(result.continuation)
        transport.assert_called_once()
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.state, "undelivered")
        self.assertEqual(self.challenge.delivery_reason, "timeout")
        self.assertEqual(
            consent_challenges.expire_challenges(now=self.now + timedelta(minutes=16)),
            1,
        )
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.state, "expired")

    def test_queue_expiry_and_crash_after_sending_are_terminal(self) -> None:
        self.assertEqual(
            consent_challenges.expire_challenges(now=self.now + timedelta(minutes=15)),
            1,
        )
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.state, "expired")
        OrgApiConsentChallenge.objects.filter(pk=self.run.pk).update(
            state="sending",
            sent_at=self.now,
            expires_at=self.now + timedelta(minutes=15),
        )
        self.assertEqual(
            consent_challenges.expire_challenges(now=self.now + timedelta(minutes=15)),
            1,
        )
        with patch("org.api_connections.consent_challenges.request_bytes") as transport:
            step_run(self.run.pk, fence=self.fence)
        transport.assert_not_called()

    def test_changed_snapshot_and_operator_block_never_send(self) -> None:
        self.row.outbound_generation += 1
        self.row.save(update_fields=["outbound_generation"])
        with patch("org.api_connections.consent_challenges.request_bytes") as transport:
            result = step_run(self.run.pk, fence=self.fence)
        transport.assert_not_called()
        self.assertEqual(result.error_code, "consent_challenge_stale")

    def test_delivery_shares_actual_send_spacing_across_orgs(self) -> None:
        other, actor = make_connection()
        later = self.now + timedelta(minutes=1)
        with patch("django.utils.timezone.now", return_value=later):
            other_run = consent_challenges.request_consent(
                other, ["mmr_push"], actor, config_version=1
            )
            other_fence = acquire_lease(other_run.pk)
            self.fence = acquire_lease(self.run.pk)
            with patch(
                "org.api_connections.consent_challenges.request_bytes",
                return_value=SafeHttpRawResponse(
                    status=204, body=b"", retry_after=None
                ),
            ) as transport:
                step_run(self.run.pk, fence=self.fence)
                result = step_run(other_run.pk, fence=other_fence)
            transport.assert_called_once()
        self.assertEqual(result.error_code, "consent_origin_limited")
        self.assertFalse(result.continuation)
        self.assertEqual(
            OrgApiConsentChallenge.objects.get(pk=other_run.pk).state, "queued"
        )
        other_run.refresh_from_db()
        self.assertEqual(other_run.lease_expires_at, later + timedelta(minutes=1))

    def test_raw_transport_sets_fixed_user_agent(self) -> None:
        self.dns.stop()
        with patch("common.safe_http.client.pinned_pool") as pool:
            response = pool.return_value.urlopen.return_value
            response.status = 204
            response.headers = {}
            response.read1.return_value = b""
            step_run(self.run.pk, fence=self.fence)
        call = pool.return_value.urlopen.call_args
        self.assertEqual(call.kwargs["headers"]["User-Agent"], "DraftForge-Consent/1")
        self.assertNotIn("Authorization", call.kwargs["headers"])
        self.assertFalse(call.kwargs["retries"])
        self.assertFalse(call.kwargs["redirect"])
        self.assertLessEqual(call.kwargs["timeout"].connect_timeout, 5)


@override_settings(DEBUG=True, ORG_API_CREDENTIAL_KEYS="")
class FakeConsentTransportTests(TestCase):
    def test_fixture_origin_receives_challenge_without_recording_it(self) -> None:
        install_fake_transport()
        self.addCleanup(uninstall_fake_transport)
        origin = canonical_origin(FAKE_ORIGINS[0])
        body = {
            "type": "draftforge.consent_challenge",
            "version": 1,
            "challenge": NONCE,
            "connection_ref": "dfconn_" + "b" * 16,
            "organization_id": 1,
            "capabilities": ["mmr_push"],
            "expires_at": "2026-11-30T12:15:00Z",
        }
        response = consent_challenges.request_bytes(
            SafeHttpRequest(url=origin + CHALLENGE_PATH, method="POST", body=body),
            permit=OutboundPermit(
                origin=origin, purpose="consent_challenge", connection_id=1
            ),
            deadline=time.monotonic() + 5,
            max_bytes=4096,
        )
        self.assertEqual(response.status, 202)
        self.assertEqual(fake_consent_challenge(body["connection_ref"]), NONCE)
        self.assertNotIn(NONCE, json.dumps(fake_calls()))
        with self.assertRaises(SafeHttpError):
            consent_challenges.request_bytes(
                SafeHttpRequest(url=origin + "/health", method="POST", body=body),
                permit=OutboundPermit(
                    origin=origin, purpose="consent_challenge", connection_id=1
                ),
                deadline=time.monotonic() + 5,
            )
