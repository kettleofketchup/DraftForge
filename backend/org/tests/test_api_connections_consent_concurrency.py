import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.db import connection, connections
from django.test import TransactionTestCase
from django.utils import timezone

from app.models import CustomUser
from org.api_connections.consent_challenges import request_consent
from org.api_connections.consent_limits import ConsentLimitError
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiSyncRun,
)
from org.tests.test_api_connections_consent_challenge import history, make_connection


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
