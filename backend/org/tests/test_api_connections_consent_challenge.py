from datetime import datetime, timedelta
from unittest.mock import patch

from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from pydantic import ValidationError
from rest_framework.exceptions import PermissionDenied

from app.models import CustomUser
from common.safe_http.tls import SafeHttpError
from org.api_connections.consent import consent_is_valid, consent_state
from org.api_connections.consent_challenges import request_consent
from org.api_connections.consent_limits import (
    ConsentLimitError,
    destination_keys,
    record_challenge_outcome,
)
from org.api_connections.consent_types import ConsentChallengeRequest
from org.api_tokens.tokens import issue_token
from org.features import FeatureKey, set_org_feature
from org.models import (
    Organization,
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiOriginSuppression,
    OrgApiSyncRun,
)
from tests.helpers.destination_consent import consent_connection


def make_connection(
    *,
    origin: str = "https://adapter.example.com",
    org: Organization | None = None,
    actor: CustomUser | None = None,
) -> tuple[OrgApiConnection, CustomUser]:
    org = org or Organization.objects.create(name="Consent admission")
    actor = actor or CustomUser.objects.create_user(username=f"consent-{org.pk}")
    org.admins.add(actor)
    set_org_feature(org, FeatureKey.MMR_SYNC, enabled=True, actor=None)
    connection = issue_token(
        org, actor, f"Adapter {org.api_connections.count()}"
    ).token.connection
    connection.outbound_base_url = origin
    connection.save(update_fields=["outbound_base_url"])
    return connection, actor


def history(
    connection: OrgApiConnection,
    *,
    at: datetime,
    count: int,
    origin: str | None = None,
    renewal: bool = False,
    state: str = "consumed",
) -> None:
    canonical, domain = destination_keys(origin or connection.outbound_base_url)
    OrgApiConsentChallenge.objects.bulk_create(
        [
            OrgApiConsentChallenge(
                connection=connection,
                organization_id=connection.organization_id,
                origin=canonical,
                registrable_domain=domain,
                created_at=at,
                state=state,
                is_renewal=renewal,
                capabilities=["mmr_push"],
            )
            for _ in range(count)
        ]
    )


class DestinationKeysTests(SimpleTestCase):
    def test_keys_canonicalize_and_share_only_registrable_domains(self) -> None:
        cases = {
            "https://A.Example.CO.UK/path": (
                "https://a.example.co.uk:443",
                "example.co.uk",
            ),
            "https://tenant.github.io": (
                "https://tenant.github.io:443",
                "tenant.github.io",
            ),
            "https://other.github.io": (
                "https://other.github.io:443",
                "other.github.io",
            ),
            "https://8.8.8.8": ("https://8.8.8.8:443", "8.8.8.8"),
            "https://[2606:4700:4700::1111]": (
                "https://[2606:4700:4700::1111]:443",
                "2606:4700:4700::1111",
            ),
            "https://one.adapter.test": (
                "https://one.adapter.test:443",
                "adapter.test",
            ),
        }
        with patch(
            "requests.sessions.Session.send", side_effect=AssertionError("PSL network")
        ):
            for value, expected in cases.items():
                with self.subTest(value=value):
                    self.assertEqual(destination_keys(value), expected)

    def test_request_validation_is_strict(self) -> None:
        valid = {"config_version": 1, "capabilities": ["mmr_push", "mmr_pull"]}
        self.assertEqual(
            ConsentChallengeRequest.model_validate(valid).capabilities,
            valid["capabilities"],
        )
        for override in (
            {"capabilities": []},
            {"capabilities": ["mmr_push", "mmr_push"]},
            {"capabilities": ["unknown"]},
            {"config_version": True},
            {"config_version": "1"},
            {"config_version": 0},
            {"extra": True},
        ):
            with self.subTest(override=override), self.assertRaises(ValidationError):
                ConsentChallengeRequest.model_validate(valid | override)


class ConsentAdmissionTests(TestCase):
    def setUp(self) -> None:
        self.connection, self.actor = make_connection()
        self.now = timezone.now()
        self.clock = patch("django.utils.timezone.now", return_value=self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.dns = patch(
            "common.safe_http.client.public_answers", return_value=["8.8.8.8"]
        )
        self.dns.start()
        self.addCleanup(self.dns.stop)

    def request(
        self, connection: OrgApiConnection | None = None, *, renewal: bool = False
    ) -> OrgApiSyncRun:
        return request_consent(
            connection or self.connection,
            ["mmr_push"],
            self.actor,
            config_version=1,
            is_renewal=renewal,
        )

    def refuse(
        self,
        code: str,
        *,
        status: int = 429,
        connection: OrgApiConnection | None = None,
        renewal: bool = False,
        next_at: datetime | None = None,
    ) -> None:
        before = (OrgApiConsentChallenge.objects.count(), OrgApiSyncRun.objects.count())
        with self.assertRaises(ConsentLimitError) as caught:
            self.request(connection, renewal=renewal)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(caught.exception.status_code, status)
        if next_at is not None:
            self.assertEqual(caught.exception.next_allowed_at, next_at)
        self.assertEqual(
            before,
            (OrgApiConsentChallenge.objects.count(), OrgApiSyncRun.objects.count()),
        )

    def test_admission_reserves_a_secret_free_run_and_audits(self) -> None:
        run = self.request()
        row = self.connection.consent_challenges.get()
        self.assertEqual(run.pk, row.pk)
        self.assertEqual(run.kind, "consent_challenge")
        self.assertEqual(row.capabilities, ["mmr_push"])
        self.assertEqual(row.origin, "https://adapter.example.com:443")
        self.assertEqual(row.registrable_domain, "example.com")
        self.assertEqual(row.nonce_hash, "")
        self.assertIsNone(row.sent_at)
        self.assertEqual(row.state, "queued")
        self.assertEqual(row.outbound_generation, self.connection.outbound_generation)
        self.assertEqual(row.key_version, self.connection.key_version)
        self.assertEqual(run.config_snapshot, {})
        self.assertEqual(run.checkpoint.phase, "snapshot")
        self.assertEqual(OrgApiConsentOriginBudget.objects.count(), 2)
        self.assertEqual(
            self.connection.organization.logs.filter(
                action="api_connection_consent_requested"
            ).count(),
            1,
        )

    def test_admission_preconditions_and_stale_snapshots(self) -> None:
        for field, value, code in (
            ("archived_at", self.now, "connection_archived"),
            ("enabled", False, "connection_disabled"),
            ("inbound_enabled", False, "inbound_disabled"),
            ("legacy_multi_credential", True, "consent_requires_connection_key"),
            ("outbound_base_url", "", "invalid_url"),
            ("outbound_base_url", "http://example.com", "invalid_url"),
            ("config_version", 2, "configuration_changed"),
        ):
            with self.subTest(field=field, value=value):
                old = getattr(self.connection, field)
                OrgApiConnection.objects.filter(pk=self.connection.pk).update(
                    **{field: value}
                )
                self.refuse(code, status=409 if code != "invalid_url" else 400)
                OrgApiConnection.objects.filter(pk=self.connection.pk).update(
                    **{field: old}
                )
        self.connection.tokens.update(revoked_at=self.now)
        self.refuse("consent_requires_connection_key", status=409)

    def test_legacy_key_is_not_accepted(self) -> None:
        self.connection.tokens.update(legacy_credential=True)
        self.refuse("consent_requires_connection_key", status=409)

    def test_current_active_admin_and_entitled_capabilities_are_required(self) -> None:
        outsider = CustomUser.objects.create_user(username="outsider")
        with self.assertRaises(PermissionDenied):
            request_consent(self.connection, ["mmr_push"], outsider, config_version=1)
        self.actor.is_active = False
        self.actor.save(update_fields=["is_active"])
        with self.assertRaises(PermissionDenied):
            self.request()
        self.actor.is_active = True
        self.actor.save(update_fields=["is_active"])
        for capability in ("mmr_push", "mmr_pull", "promotion_push"):
            set_org_feature(
                self.connection.organization,
                FeatureKey.MMR_SYNC,
                enabled=False,
                actor=None,
            )
            with (
                self.subTest(capability=capability),
                self.assertRaises(PermissionDenied),
            ):
                request_consent(
                    self.connection, [capability], self.actor, config_version=1
                )
        self.assertFalse(OrgApiSyncRun.objects.exists())

    def test_public_destination_resolution_is_required_without_sending(self) -> None:
        with patch(
            "common.safe_http.client.public_answers",
            side_effect=SafeHttpError("private_address"),
        ):
            self.refuse("invalid_url", status=400)
        self.assertFalse(OrgApiConsentOriginBudget.objects.exists())

    def test_one_open_and_send_cooldown_exact_boundary(self) -> None:
        run = self.request()
        self.refuse(
            "consent_cooldown", status=409, next_at=self.now + timedelta(minutes=15)
        )
        self.connection.consent_challenges.filter(pk=run.pk).update(
            state="consumed",
            sent_at=self.now - timedelta(minutes=10) + timedelta(microseconds=1),
        )
        self.refuse("consent_cooldown", next_at=self.now + timedelta(microseconds=1))
        self.connection.consent_challenges.update(
            sent_at=self.now - timedelta(minutes=10)
        )
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=10)
        )
        self.request()

    def test_connection_six_and_org_twenty_daily_boundaries(self) -> None:
        history(self.connection, at=self.now - timedelta(hours=1), count=5)
        self.request()
        self.connection.consent_challenges.filter(state="queued").update(
            state="consumed"
        )
        self.refuse("consent_daily_limit", next_at=self.now + timedelta(hours=23))
        OrgApiConsentChallenge.objects.all().delete()
        OrgApiConsentOriginBudget.objects.all().delete()
        other, _ = make_connection(org=self.connection.organization, actor=self.actor)
        history(other, at=self.now - timedelta(hours=1), count=19)
        self.request()
        another, _ = make_connection(
            org=self.connection.organization,
            actor=self.actor,
            origin="https://other.invalid",
        )
        self.refuse(
            "consent_daily_limit",
            connection=another,
            next_at=self.now + timedelta(hours=23),
        )

    def test_queued_and_sending_reservations_share_origin_and_domain_minute(
        self,
    ) -> None:
        for origin in ("https://adapter.example.com", "https://sibling.example.com"):
            for state in ("queued", "sending"):
                with self.subTest(origin=origin, state=state):
                    OrgApiConsentChallenge.objects.all().delete()
                    OrgApiConsentOriginBudget.objects.all().delete()
                    run = self.request()
                    self.connection.consent_challenges.filter(pk=run.pk).update(
                        state=state
                    )
                    other, actor = make_connection(origin=origin)
                    with self.assertRaises(ConsentLimitError) as caught:
                        request_consent(other, ["mmr_push"], actor, config_version=1)
                    self.assertEqual(caught.exception.code, "consent_origin_limited")
                    self.assertEqual(
                        caught.exception.next_allowed_at,
                        self.now + timedelta(minutes=1),
                    )

    def test_shared_spacing_opens_at_exact_minute(self) -> None:
        self.request()
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        other, actor = make_connection()
        run = request_consent(other, ["mmr_push"], actor, config_version=1)
        self.assertEqual(run.state, "queued")

    def test_first_time_thirty_and_renewal_sixty_are_independent(self) -> None:
        other, _ = make_connection()
        history(other, at=self.now - timedelta(hours=1), count=29)
        self.request()
        self.connection.consent_challenges.filter(state="queued").update(
            state="consumed"
        )
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        self.refuse("consent_origin_limited", next_at=self.now + timedelta(hours=23))
        consent_connection(self.connection, self.actor, ["mmr_push"])
        self.request(renewal=True)
        self.connection.consent_challenges.filter(state="queued").update(
            state="consumed"
        )
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        history(other, at=self.now - timedelta(hours=1), count=59, renewal=True)
        self.refuse(
            "consent_origin_limited",
            renewal=True,
            next_at=self.now + timedelta(hours=23),
        )
        self.assertEqual(
            OrgApiConsentChallenge.objects.filter(is_renewal=True).count(), 60
        )

    def test_five_distinct_orgs_but_existing_org_can_request(self) -> None:
        for _ in range(4):
            other, _ = make_connection()
            history(other, at=self.now - timedelta(hours=1), count=1)
        self.request()
        newcomer, actor = make_connection()
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        with self.assertRaises(ConsentLimitError) as caught:
            request_consent(newcomer, ["mmr_push"], actor, config_version=1)
        self.assertEqual(caught.exception.code, "consent_origin_limited")
        sibling, _ = make_connection(org=self.connection.organization, actor=self.actor)
        self.request(sibling)

    def test_private_suffix_tenants_do_not_share_allowance(self) -> None:
        self.connection.outbound_base_url = "https://tenant.github.io"
        self.connection.save(update_fields=["outbound_base_url"])
        self.request()
        other, actor = make_connection(origin="https://other.github.io")
        request_consent(other, ["mmr_push"], actor, config_version=1)
        self.assertEqual(OrgApiSyncRun.objects.count(), 2)

    def test_renewal_cannot_be_forged_or_include_unconsented_capability(self) -> None:
        self.refuse("consent_renewal_invalid", status=409, renewal=True)
        consent_connection(self.connection, self.actor, ["mmr_push"])
        with self.assertRaises(ConsentLimitError) as caught:
            request_consent(
                self.connection,
                ["mmr_pull", "mmr_push"],
                self.actor,
                config_version=1,
                is_renewal=True,
            )
        self.assertEqual(caught.exception.code, "consent_renewal_invalid")
        self.connection.destination_consents.update(expires_at=self.now)
        self.refuse("consent_renewal_invalid", status=409, renewal=True)

    def test_transaction_failure_leaves_no_run_or_budget(self) -> None:
        with patch(
            "org.api_connections.consent_challenges.OrgApiSyncRun.objects.create",
            side_effect=OperationalError("locked"),
        ):
            with self.assertRaises(OperationalError):
                self.request()
        self.assertFalse(OrgApiConsentChallenge.objects.exists())
        self.assertFalse(OrgApiConsentOriginBudget.objects.exists())
        self.assertFalse(OrgApiSyncRun.objects.exists())

    def test_request_validation_runs_at_service_boundary(self) -> None:
        for capabilities in ([], ["mmr_push", "mmr_push"], ["other"]):
            with (
                self.subTest(capabilities=capabilities),
                self.assertRaises(ValidationError),
            ):
                request_consent(
                    self.connection, capabilities, self.actor, config_version=1
                )
        self.assertFalse(OrgApiConsentChallenge.objects.exists())

    def test_operator_domain_block_refuses_and_invalidates_existing_consent(
        self,
    ) -> None:
        consent_connection(self.connection, self.actor, ["mmr_push"])
        for kind, key in (
            ("origin", "https://adapter.example.com:443"),
            ("domain", "example.com"),
        ):
            with self.subTest(kind=kind):
                row = OrgApiOriginSuppression.objects.create(
                    kind=kind, key=key, reason="operator"
                )
                self.refuse("consent_origin_blocked", status=409)
                self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
                self.refuse("consent_origin_blocked", status=409, renewal=True)
                row.delete()
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))

    @override_settings(ORG_API_CONSENT_BLOCKED_ORIGINS=["example.com"])
    def test_blocked_domain_setting_refuses_and_invalidates(self) -> None:
        consent_connection(self.connection, self.actor, ["mmr_push"])
        self.refuse("consent_origin_blocked", status=409)
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))

    def test_410_suppresses_only_origin_first_time_not_renewal_or_sibling(self) -> None:
        consent_connection(self.connection, self.actor, ["mmr_push"])
        run = self.request()
        self.connection.consent_challenges.filter(pk=run.pk).update(state="sending")
        row = self.connection.consent_challenges.get(pk=run.pk)
        record_challenge_outcome(row, state="opted_out", now=self.now)
        self.assertEqual(OrgApiOriginSuppression.objects.get().kind, "origin")
        self.refuse("consent_origin_suppressed", next_at=self.now + timedelta(days=30))
        self.assertTrue(consent_is_valid(self.connection, "mmr_push"))
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        self.request(renewal=True)
        sibling, actor = make_connection(origin="https://sibling.example.com")
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        request_consent(sibling, ["mmr_push"], actor, config_version=1)

    def test_unanswered_is_per_org_on_origin_and_domain_and_idempotent(self) -> None:
        for number, state in enumerate(
            ("expired", "undelivered", "unknown_connection", "expired", "undelivered")
        ):
            row = OrgApiConsentChallenge.objects.create(
                connection=self.connection,
                organization_id=self.connection.organization_id,
                origin="https://adapter.example.com:443",
                registrable_domain="example.com",
                state="sending",
                created_at=self.now - timedelta(hours=6 - number),
            )
            record_challenge_outcome(row, state=state, now=self.now)
            record_challenge_outcome(row, state=state, now=self.now)
        self.assertEqual(
            OrgApiOriginSuppression.objects.filter(reason="unanswered").count(), 2
        )
        self.refuse("consent_origin_suppressed", next_at=self.now + timedelta(days=7))
        sibling, _ = make_connection(
            org=self.connection.organization,
            actor=self.actor,
            origin="https://sibling.example.com",
        )
        self.refuse("consent_origin_suppressed", connection=sibling)
        other, actor = make_connection()
        request_consent(other, ["mmr_push"], actor, config_version=1)
        self.assertFalse(
            OrgApiOriginSuppression.objects.filter(reason="opted_out").exists()
        )

    def test_success_resets_unanswered_and_consumed_outcome_cannot_be_overwritten(
        self,
    ) -> None:
        run = self.request()
        row = self.connection.consent_challenges.get(pk=run.pk)
        self.connection.consent_challenges.update(state="sending")
        OrgApiConsentOriginBudget.objects.update(
            unanswered_by_org={str(self.connection.organization_id): 4}
        )
        record_challenge_outcome(row, state="consumed", now=self.now)
        record_challenge_outcome(row, state="opted_out", now=self.now)
        row.refresh_from_db()
        self.assertEqual(row.state, "consumed")
        self.assertFalse(OrgApiOriginSuppression.objects.exists())
        for budget in OrgApiConsentOriginBudget.objects.all():
            self.assertEqual(
                budget.unanswered_by_org[str(self.connection.organization_id)], 0
            )

    def test_expired_suppression_does_not_block_and_state_reports_next_allowance(
        self,
    ) -> None:
        OrgApiOriginSuppression.objects.create(
            kind="domain",
            key="example.com",
            reason="unanswered",
            org=self.connection.organization,
            until=self.now,
        )
        self.request()
        state = consent_state(self.connection).challenge
        self.assertEqual(state.next_allowed_at, self.now + timedelta(minutes=15))

    def test_actor_deactivation_during_dns_cannot_reserve(self) -> None:
        def deactivate(*_args: object) -> frozenset[str]:
            CustomUser.objects.filter(pk=self.actor.pk).update(is_active=False)
            return frozenset({"8.8.8.8"})

        with patch("common.safe_http.client.public_answers", side_effect=deactivate):
            with self.assertRaises(PermissionDenied):
                self.request()
        self.assertFalse(OrgApiConsentChallenge.objects.exists())

    def test_suppressed_origin_is_rejected_before_dns(self) -> None:
        OrgApiOriginSuppression.objects.create(
            kind="origin",
            key="https://adapter.example.com:443",
            reason="operator",
        )
        with patch(
            "common.safe_http.client.public_answers",
            side_effect=AssertionError("blocked DNS"),
        ):
            self.refuse("consent_origin_blocked", status=409)

    def test_domain_daily_and_distinct_org_limits_include_sibling_origins(self) -> None:
        other, _ = make_connection(origin="https://sibling.example.com")
        history(other, at=self.now - timedelta(hours=1), count=30)
        self.refuse("consent_origin_limited", next_at=self.now + timedelta(hours=23))
        OrgApiConsentChallenge.objects.all().delete()
        for index in range(5):
            donor, _ = make_connection(origin=f"https://host{index}.example.com")
            history(donor, at=self.now - timedelta(hours=1), count=1)
        self.refuse("consent_origin_limited", next_at=self.now + timedelta(hours=23))

    def test_renewal_sixtieth_slot_and_shared_minute_with_first_time(self) -> None:
        consent_connection(self.connection, self.actor, ["mmr_push"])
        donor, _ = make_connection(origin="https://sibling.example.com")
        history(donor, at=self.now - timedelta(hours=1), count=59, renewal=True)
        self.request(renewal=True)
        newcomer, actor = make_connection(origin="https://another.example.com")
        with self.assertRaises(ConsentLimitError) as caught:
            request_consent(newcomer, ["mmr_push"], actor, config_version=1)
        self.assertEqual(caught.exception.code, "consent_origin_limited")
        self.assertEqual(
            caught.exception.next_allowed_at, self.now + timedelta(minutes=1)
        )
        self.connection.consent_challenges.filter(state="queued").update(
            state="consumed"
        )
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        self.refuse("consent_origin_limited", renewal=True)
        request_consent(newcomer, ["mmr_push"], actor, config_version=1)

    def test_daily_window_opens_at_exact_twenty_four_hours(self) -> None:
        history(self.connection, at=self.now - timedelta(days=1), count=6)
        self.request()

    def test_four_unanswered_do_not_suppress_and_other_org_success_does_not_reset(
        self,
    ) -> None:
        run = self.request()
        row = self.connection.consent_challenges.get(pk=run.pk)
        OrgApiConsentOriginBudget.objects.update(
            unanswered_by_org={str(self.connection.organization_id): 3}
        )
        record_challenge_outcome(row, state="unknown_connection", now=self.now)
        self.assertFalse(OrgApiOriginSuppression.objects.exists())
        OrgApiConsentOriginBudget.objects.update(
            last_sent_at=self.now - timedelta(minutes=1)
        )
        other, actor = make_connection()
        other_run = request_consent(other, ["mmr_push"], actor, config_version=1)
        record_challenge_outcome(
            other.consent_challenges.get(pk=other_run.pk),
            state="consumed",
            now=self.now,
        )
        for budget in OrgApiConsentOriginBudget.objects.all():
            self.assertEqual(
                budget.unanswered_by_org[str(self.connection.organization_id)], 4
            )

    def test_failed_renewals_leave_live_consent_and_other_orgs_alone(self) -> None:
        other, other_actor = make_connection()
        consent_connection(self.connection, self.actor, ["mmr_push"])
        consent_connection(other, other_actor, ["mmr_push"])
        for state in ("opted_out", "unknown_connection", "undelivered", "expired"):
            with self.subTest(state=state):
                run = self.request(renewal=True)
                row = self.connection.consent_challenges.get(pk=run.pk)
                OrgApiConsentChallenge.objects.filter(pk=row.pk).update(state="sending")
                row.refresh_from_db()
                record_challenge_outcome(row, state=state, now=self.now)
                OrgApiConsentChallenge.objects.filter(pk=row.pk).update(
                    created_at=self.now - timedelta(days=1)
                )
                OrgApiConsentOriginBudget.objects.update(last_sent_at=None)
                self.assertTrue(consent_is_valid(self.connection, "mmr_push"))
                self.assertTrue(consent_is_valid(other, "mmr_push"))
        request_consent(
            other, ["mmr_push"], other_actor, config_version=1, is_renewal=True
        )
