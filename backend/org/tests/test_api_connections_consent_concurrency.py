import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from uuid import UUID

from django.db import connection, connections
from django.test import TransactionTestCase
from django.utils import timezone

from app.models import CustomUser
from common.safe_http.types import SafeHttpRawResponse
from org.api_connections.consent import grant_consent
from org.api_connections.consent_challenges import request_consent
from org.api_connections.consent_limits import ConsentLimitError, destination_keys
from org.api_connections.consent_types import ConsentHello
from org.api_connections.orchestration import claim_work, step_run
from org.api_connections.runs import acquire_lease
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiDestinationConsent,
    OrgApiSyncRun,
    OrgApiToken,
)
from org.tests.test_api_connections_consent_challenge import history, make_connection
from tests.helpers.destination_consent import consent_connection


class ConsentAdmissionConcurrencyTests(TransactionTestCase):
    def setUp(self) -> None:
        self.first, self.first_actor = make_connection()
        self.second, self.second_actor = make_connection()
        self.now = timezone.now()

    def race(self) -> list[str]:
        self.assertEqual(connection.vendor, "sqlite")
        self.assertEqual(
            connection.settings_dict["OPTIONS"]["transaction_mode"], "IMMEDIATE"
        )
        self.assertFalse(
            connection.creation.is_in_memory_db(connection.settings_dict["NAME"])
        )
        barrier = threading.Barrier(2, timeout=10)

        def attempt(connection_id: int, actor_id: int) -> str:
            try:
                snapshot = OrgApiConnection.objects.get(pk=connection_id)
                actor = CustomUser.objects.get(pk=actor_id)
                barrier.wait()
                try:
                    request_consent(snapshot, ["mmr_push"], actor, config_version=1)
                    return "admitted"
                except ConsentLimitError as exc:
                    return exc.code
            finally:
                connections.close_all()

        with (
            patch(
                "common.safe_http.client.public_answers",
                return_value=frozenset({"8.8.8.8"}),
            ),
            patch("django.utils.timezone.now", return_value=self.now),
        ):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [
                    pool.submit(attempt, row.pk, actor.pk)
                    for row, actor in (
                        (self.first, self.first_actor),
                        (self.second, self.second_actor),
                    )
                ]
                return [future.result(timeout=60) for future in futures]

    def test_last_minute_admits_exactly_one_across_orgs(self) -> None:
        self.assertCountEqual(self.race(), ["admitted", "consent_origin_limited"])
        self.assertEqual(
            OrgApiConsentChallenge.objects.filter(state="queued").count(), 1
        )
        self.assertEqual(OrgApiSyncRun.objects.count(), 1)
        self.assertEqual(OrgApiConsentOriginBudget.objects.count(), 2)

    def test_last_daily_allowance_admits_exactly_one_across_orgs(self) -> None:
        donor, _ = make_connection()
        history(donor, at=self.now - timedelta(hours=1), count=29)
        self.assertCountEqual(self.race(), ["admitted", "consent_origin_limited"])
        self.assertEqual(OrgApiConsentChallenge.objects.count(), 30)
        self.assertEqual(OrgApiSyncRun.objects.count(), 1)

    def test_sibling_hosts_cannot_race_domain_allowance(self) -> None:
        self.second.outbound_base_url = "https://sibling.example.com"
        self.second.save(update_fields=["outbound_base_url"])
        self.assertCountEqual(self.race(), ["admitted", "consent_origin_limited"])
        self.assertEqual(OrgApiSyncRun.objects.count(), 1)

    def test_same_org_daily_limit_is_atomic_across_destinations(self) -> None:
        self.second.organization = self.first.organization
        self.second.outbound_base_url = "https://independent.example.net"
        self.second.save(update_fields=["organization", "outbound_base_url"])
        self.second.tokens.update(organization=self.first.organization)
        self.first.organization.admins.add(self.second_actor)
        donor, _ = make_connection(org=self.first.organization, actor=self.first_actor)
        history(donor, at=self.now - timedelta(hours=1), count=19)
        self.assertCountEqual(self.race(), ["admitted", "consent_daily_limit"])
        self.assertEqual(OrgApiConsentChallenge.objects.count(), 20)
        self.assertEqual(OrgApiSyncRun.objects.count(), 1)


class ConsentSendConcurrencyTests(TransactionTestCase):
    def setUp(self) -> None:
        self.first, self.first_actor = make_connection()
        self.second, self.second_actor = make_connection()
        self.now = timezone.now()

    def admit(
        self,
        row: OrgApiConnection,
        actor: CustomUser,
        at: timedelta,
        *,
        renewal: bool = False,
    ) -> OrgApiSyncRun:
        with (
            patch(
                "common.safe_http.client.public_answers",
                return_value=frozenset({"8.8.8.8"}),
            ),
            patch("django.utils.timezone.now", return_value=self.now + at),
        ):
            if renewal:
                consent_connection(row, actor, ["mmr_push"])
            return request_consent(
                row, ["mmr_push"], actor, config_version=1, is_renewal=renewal
            )

    def race_sends(
        self, runs: list[OrgApiSyncRun], at: timedelta
    ) -> tuple[list[str | None], int]:
        barrier = threading.Barrier(len(runs), timeout=10)
        response = SafeHttpRawResponse(status=204, body=b"", retry_after=None)

        def attempt(run_id: UUID) -> str | None:
            try:
                fence = acquire_lease(run_id)
                assert fence is not None
                barrier.wait()
                return step_run(run_id, fence=fence).error_code
            finally:
                connections.close_all()

        with (
            patch("django.utils.timezone.now", return_value=self.now + at),
            patch(
                "org.api_connections.consent_challenges.request_bytes",
                return_value=response,
            ) as transport,
            ThreadPoolExecutor(max_workers=len(runs)) as pool,
        ):
            codes = [
                future.result(timeout=60)
                for future in [pool.submit(attempt, run.pk) for run in runs]
            ]
        return codes, transport.call_count

    def test_late_reservations_send_exactly_once_per_minute(self) -> None:
        first = self.admit(self.first, self.first_actor, timedelta())
        second = self.admit(self.second, self.second_actor, timedelta(minutes=1))
        codes, sends = self.race_sends([first, second], timedelta(minutes=1))
        self.assertEqual(sends, 1)
        self.assertCountEqual(codes, [None, "consent_origin_limited"])
        self.assertEqual(
            OrgApiConsentChallenge.objects.filter(state="delivered").count(), 1
        )
        self.assertEqual(
            OrgApiConsentChallenge.objects.filter(state="queued").count(), 1
        )

    def test_queued_renewal_is_not_overtaken_by_first_time_request(self) -> None:
        renewal = self.admit(self.first, self.first_actor, timedelta(), renewal=True)
        first_time = self.admit(self.second, self.second_actor, timedelta(minutes=1))
        codes, sends = self.race_sends([first_time], timedelta(minutes=1))
        self.assertEqual((codes, sends), (["consent_origin_limited"], 0))
        codes, sends = self.race_sends([renewal], timedelta(minutes=1))
        self.assertEqual((codes, sends), ([None], 1))
        self.assertEqual(
            OrgApiConsentChallenge.objects.get(pk=first_time.pk).state, "queued"
        )

    def test_worker_claims_renewal_before_older_first_time_work(self) -> None:
        self.admit(self.second, self.second_actor, timedelta())
        renewal = self.admit(
            self.first, self.first_actor, timedelta(minutes=1), renewal=True
        )
        now = self.now + timedelta(minutes=1)
        with patch("org.api_connections.orchestration.schedule_due_pulls"):
            claims = claim_work(now=now, limit=1)
        self.assertEqual([item.run_id for item in claims], [renewal.pk])


class ConsentProofConcurrencyTests(TransactionTestCase):
    def test_simultaneous_hellos_consume_only_once(self) -> None:
        row, _ = make_connection()
        now = timezone.now()
        nonce = "dfc_" + "n" * 43
        origin, domain = destination_keys(row.outbound_base_url)
        challenge = OrgApiConsentChallenge.objects.create(
            connection=row,
            organization=row.organization,
            origin=origin,
            registrable_domain=domain,
            state="sending",
            capabilities=["mmr_push"],
            nonce_hash=hashlib.sha256(nonce.encode()).hexdigest(),
            sent_at=now,
            expires_at=now + timedelta(minutes=15),
            key_version=row.key_version,
            outbound_generation=row.outbound_generation,
        )
        payload = ConsentHello.model_validate(
            {
                "type": "draftforge.consent",
                "version": 1,
                "challenge": nonce,
                "connection_ref": row.public_ref,
                "capabilities": ["mmr_push"],
            }
        )
        barrier = threading.Barrier(2, timeout=10)
        token_id = row.tokens.get().pk

        def hello() -> str:
            try:
                token = OrgApiToken.objects.get(pk=token_id)
                barrier.wait()
                try:
                    grant_consent(token, payload)
                    return "granted"
                except ConsentLimitError as exc:
                    return exc.code
            finally:
                connections.close_all()

        with (
            patch("org.api_connections.consent_recovery.org_api_sync_sweep.delay"),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            futures = [pool.submit(hello) for _ in range(2)]
            results = [future.result(timeout=60) for future in futures]
        self.assertCountEqual(results, ["granted", "consent_challenge_invalid"])
        challenge.refresh_from_db()
        self.assertEqual(challenge.state, "consumed")
        self.assertEqual(OrgApiDestinationConsent.objects.count(), 1)
