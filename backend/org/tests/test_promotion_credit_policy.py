import json
from dataclasses import replace

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from config.promotion_sync import OrgPromotionBinding, PromotionSyncConfig
from org.api_connections.promotion_config import resolve_promotion_config
from org.api_connections.promotion_stream import PromotionStreamError, lock_org
from org.integration.credit_policy import ensure_credit_policy
from org.models import OrgApiConnection, OrgApiPromotionAdoption, OrgApiPromotionBinding
from org.models_promotion_policy import CreditMode, PromotionCreditPolicy
from org.models_promotion_sync import ExternalPromotionReceipt, ImmutableFieldError
from org.tests.test_api_connections_promotion_config import _AdoptionBase
from org.tests.test_promotion_sends import _SendFixture
from org.tests.test_promotion_sync_models import ExternalPromotionReceiptModelTest


class PromotionBindingModeTests(SimpleTestCase):
    def test_old_binding_defaults_to_event(self) -> None:
        config = PromotionSyncConfig.from_env(
            environ={
                "PROMOTION_SYNC_BINDINGS": json.dumps(
                    [{"org_id": "41", "guild_id": "555000000000000001", "events": []}]
                )
            }
        )
        self.assertEqual(config.for_org(41).credit_mode, "event")
        self.assertEqual(
            OrgPromotionBinding(org_id=41, guild_id=55).credit_mode, "event"
        )

    def test_unknown_credit_mode_rejected(self) -> None:
        for mode in ("unknown", "", None, True, 1, []):
            with self.subTest(mode=mode), self.assertRaises(ImproperlyConfigured):
                PromotionSyncConfig.from_env(
                    environ={
                        "PROMOTION_SYNC_BINDINGS": json.dumps(
                            [
                                {
                                    "org_id": "41",
                                    "guild_id": "55",
                                    "events": [],
                                    "credit_mode": mode,
                                }
                            ]
                        )
                    }
                )

    def test_organization_mode_preserves_required_binding_fields(self) -> None:
        binding = {
            "org_id": "41",
            "guild_id": "55",
            "events": [],
            "credit_mode": "organization",
        }
        parsed = PromotionSyncConfig.from_env(
            environ={"PROMOTION_SYNC_BINDINGS": json.dumps([binding])}
        )
        self.assertEqual(parsed.for_org(41).credit_mode, "organization")
        for field in ("org_id", "guild_id", "events"):
            with self.subTest(field=field), self.assertRaises(ImproperlyConfigured):
                PromotionSyncConfig.from_env(
                    environ={
                        "PROMOTION_SYNC_BINDINGS": json.dumps(
                            [
                                {
                                    key: value
                                    for key, value in binding.items()
                                    if key != field
                                }
                            ]
                        )
                    }
                )
        with self.assertRaises(ImproperlyConfigured):
            PromotionSyncConfig.from_env(
                environ={
                    "PROMOTION_SYNC_BINDINGS": json.dumps([{**binding, "extra": True}])
                }
            )


class PromotionPolicyAdoptionTests(_AdoptionBase):
    def test_adoption_preserves_explicit_desired_mode(self) -> None:
        legacy = settings.PROMOTION_SYNC.for_org(self.org.pk)
        config = PromotionSyncConfig(
            bindings=(replace(legacy, credit_mode="organization"),)
        )
        with self.settings(PROMOTION_SYNC=config):
            self.assertEqual(
                resolve_promotion_config(self.org.pk).binding.credit_mode,
                "organization",
            )
            self.adopt()
            self.assertEqual(
                resolve_promotion_config(self.org.pk).binding.credit_mode,
                "organization",
            )
            self.assertEqual(
                OrgApiPromotionBinding.objects.get(organization=self.org).credit_mode,
                "organization",
            )


class PromotionCreditPolicyTests(_SendFixture):
    _receipt = ExternalPromotionReceiptModelTest._receipt

    def test_empty_history_initializes_requested_policy(self) -> None:
        with transaction.atomic():
            policy = ensure_credit_policy(lock_org(self.org.pk), "organization")
        self.assertEqual(policy.credit_mode, "organization")
        self.assertEqual(policy.revision, 1)
        self.assertIsNotNone(policy.created_at)
        self.assertIsNotNone(policy.updated_at)
        with transaction.atomic():
            replay = ensure_credit_policy(lock_org(self.org.pk), "organization")
        self.assertEqual(replay.pk, policy.pk)
        self.assertEqual(replay.revision, 1)

    def test_policy_mismatch_does_not_change_history(self) -> None:
        receipt = self._receipt()
        with transaction.atomic():
            policy = ensure_credit_policy(lock_org(self.org.pk), "event")
        before = ExternalPromotionReceipt.objects.filter(pk=receipt.pk).values().get()
        with self.assertRaises(PromotionStreamError) as raised, transaction.atomic():
            ensure_credit_policy(lock_org(self.org.pk), "organization")
        self.assertEqual(raised.exception.code, "credit_mode_mismatch")
        self.assertEqual(raised.exception.status, 409)
        policy.refresh_from_db()
        self.assertEqual((policy.credit_mode, policy.revision), ("event", 1))
        self.assertEqual(
            ExternalPromotionReceipt.objects.filter(pk=receipt.pk).values().get(),
            before,
        )

    def test_history_without_policy_cannot_initialize_new_mode(self) -> None:
        self._receipt()
        with self.assertRaises(PromotionStreamError), transaction.atomic():
            ensure_credit_policy(lock_org(self.org.pk), "organization")
        self.assertFalse(
            PromotionCreditPolicy.objects.filter(organization=self.org).exists()
        )
        with transaction.atomic():
            policy = ensure_credit_policy(lock_org(self.org.pk), "event")
        self.assertEqual(policy.credit_mode, "event")

    def test_existing_empty_policy_still_requires_matching_desired_mode(self) -> None:
        PromotionCreditPolicy.objects.create(organization=self.org)
        with self.assertRaises(PromotionStreamError), transaction.atomic():
            ensure_credit_policy(lock_org(self.org.pk), "organization")

    def test_policy_constraints(self) -> None:
        PromotionCreditPolicy.objects.create(organization=self.org)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PromotionCreditPolicy.objects.create(organization=self.org)
        for changes in ({"credit_mode": "unknown"}, {"revision": 0}):
            with (
                self.subTest(changes=changes),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                PromotionCreditPolicy.objects.filter(organization=self.org).update(
                    **changes
                )

    def test_receipt_mode_requires_derived_update_guard(self) -> None:
        receipt = self._receipt()
        self.assertEqual(receipt.credit_mode, CreditMode.EVENT)
        receipt.credit_mode = CreditMode.ORGANIZATION
        with self.assertRaises(ImmutableFieldError):
            receipt.save(update_fields=["credit_mode"])
        with self.assertRaises(ImmutableFieldError):
            ExternalPromotionReceipt.objects.filter(pk=receipt.pk).update(
                credit_mode="organization"
            )
        with self.assertRaises(ImmutableFieldError):
            ExternalPromotionReceipt.objects.bulk_update([receipt], ["credit_mode"])
        with ExternalPromotionReceipt.source_update():
            with self.assertRaises(ImmutableFieldError):
                receipt.save(update_fields=["credit_mode"])
        with ExternalPromotionReceipt.credit_mode_update():
            receipt.save(update_fields=["credit_mode"])
        receipt.refresh_from_db()
        self.assertEqual(receipt.credit_mode, "organization")
        with self.assertRaises(ImmutableFieldError):
            ExternalPromotionReceipt.objects.filter(pk=receipt.pk).update(
                credit_mode="event"
            )

    def test_public_binding_put_cannot_activate_organization_mode(self) -> None:
        connection = OrgApiConnection.objects.create(
            organization=self.org, name="Synthetic stream"
        )
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.put(
            f"/api/organizations/{self.org.pk}/api-connections/{connection.pk}/promotion-binding/",
            {"events": [], "credit_mode": "organization"},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["code"], "invalid_request")
        self.assertFalse(
            OrgApiPromotionBinding.objects.filter(organization=self.org).exists()
        )
        self.assertFalse(
            OrgApiPromotionAdoption.objects.filter(organization=self.org).exists()
        )
        self.assertFalse(
            PromotionCreditPolicy.objects.filter(organization=self.org).exists()
        )

    def test_adopted_binding_resolves_mode_without_changing_default(self) -> None:
        connection = OrgApiConnection.objects.create(
            organization=self.org, name="Synthetic stream"
        )
        binding = OrgApiPromotionBinding.objects.create(
            organization=self.org, connection=connection, guild_id="55"
        )
        OrgApiPromotionAdoption.objects.create(
            organization=self.org, connection=connection
        )
        self.assertEqual(
            resolve_promotion_config(self.org.pk).binding.credit_mode, "event"
        )
        binding.credit_mode = "organization"
        binding.save(update_fields=["credit_mode"])
        self.assertEqual(
            resolve_promotion_config(self.org.pk).binding.credit_mode, "organization"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrgApiPromotionBinding.objects.filter(pk=binding.pk).update(
                credit_mode="invalid"
            )
