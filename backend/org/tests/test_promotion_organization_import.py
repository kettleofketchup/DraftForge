import json
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from django.conf import settings
from django.test import override_settings, skipUnlessDBFeature

from config.promotion_sync import PromotionSyncConfig
from org.api_tokens.tokens import issue_token
from org.contributions.kinds import ContributionKind
from org.features import FeatureKey, set_org_feature
from org.integration import contacts
from org.integration.contacts import import_contact_receipts
from org.models import (
    ContributionEntry,
    ContributionPointValue,
    OrgApiPromotionAdoption,
    OrgApiPromotionBinding,
    OrgUser,
)
from org.models_promotion_policy import PromotionCreditPolicy
from org.models_promotion_sync import (
    ExternalPromotionReceipt,
    PromotionImportObservation,
)
from org.tests.test_integration_contacts import GUILD, OCCASION, _ImportBase
from org.tests.test_promotion_sync_races import WAIT, _RaceBase, _Worker


class OrganizationImportTests(_ImportBase):
    def setUp(self) -> None:
        super().setUp()
        self.promoter = self.users["promoter"]
        assert self.promoter is not None
        OrgUser.objects.get_or_create(organization=self.org, user=self.promoter)
        ContributionPointValue.objects.create(
            organization=self.org, kind=ContributionKind.PROMO_MESSAGE, points=7
        )
        self.configure()

    def configure(self, *, mode: str = "organization", mapped: bool = False) -> None:
        config = PromotionSyncConfig.from_env(
            environ={
                "PROMOTION_SYNC_BINDINGS": json.dumps(
                    [
                        {
                            "org_id": str(self.org.pk),
                            "guild_id": GUILD,
                            "credit_mode": mode,
                            "events": (
                                [
                                    {
                                        "event_id": str(self.event.pk),
                                        "occasion_id": str(OCCASION),
                                    }
                                ]
                                if mapped
                                else []
                            ),
                        }
                    ]
                )
            }
        )
        enabled = override_settings(PROMOTION_SYNC=config)
        enabled.enable()
        self.addCleanup(enabled.disable)

    def contact(self, source_id: int = 1, **overrides: Any) -> dict[str, Any]:
        return self.entry(
            source_id,
            self.recipient,
            promoter=self.promoter,
            **{"occasion_id": None, **overrides},
        )

    def assertNoImportWrites(self) -> None:
        self.assertFalse(ExternalPromotionReceipt.objects.exists())
        self.assertFalse(PromotionImportObservation.objects.exists())
        self.assertFalse(ContributionEntry.objects.nocache().exists())

    def test_guild_only_invites_followups_and_general_with_each_linkage(self) -> None:
        entries = []
        for reason in ("EVENT_INVITE", "FOLLOW_UP", "GENERAL"):
            for linkage in (
                {"occasion_id": "88"},
                {"event_date": "2026-11-01T11:00:00Z"},
                {},
            ):
                entries.append(
                    self.contact(len(entries) + 1, contact_reason=reason, **linkage)
                )
        result = self.imported(entries)
        self.assertEqual(result["credited"], 6)
        self.assertEqual(
            [row["point"] for row in result["results"]],
            ["credited"] * 6 + ["not_applicable"] * 3,
        )
        self.assertEqual(ExternalPromotionReceipt.objects.count(), 9)
        self.assertEqual(
            set(ExternalPromotionReceipt.objects.values_list("credit_mode", flat=True)),
            {"organization"},
        )
        credits = ContributionEntry.objects.nocache().filter(kind="promo_message")
        self.assertEqual(credits.count(), 6)
        self.assertEqual(sum(credits.values_list("points", flat=True)), 42)
        for credit in credits:
            self.assertIsNone(credit.event_id)
            self.assertEqual(credit.org_user.user_id, self.promoter.pk)
            self.assertEqual(credit.occurred_at, credit.external_contact.recorded_at)
        replay = self.imported(entries)
        self.assertEqual(replay["unchanged"], 9)
        self.assertEqual(credits.count(), 6)
        self.assertEqual(
            PromotionCreditPolicy.objects.get(organization=self.org).credit_mode,
            "organization",
        )

    def test_mapped_organization_contacts_keep_provenance_not_ledger_event(
        self,
    ) -> None:
        self.configure(mapped=True)
        result = self.imported(
            [
                self.contact(1, occasion_id=str(OCCASION)),
                self.contact(2, occasion_id=str(OCCASION), contact_reason="FOLLOW_UP"),
            ]
        )
        self.assertEqual(result["credited"], 2)
        self.assertEqual(
            set(ExternalPromotionReceipt.objects.values_list("event_id", flat=True)),
            {self.event.pk},
        )
        self.assertFalse(
            ContributionEntry.objects.nocache().exclude(event_id=None).exists()
        )

    def test_invalid_batch_linkage_and_caller_mode_are_atomic(self) -> None:
        for invalid in (
            {"occasion_id": "88", "event_date": "2026-11-01T11:00:00Z"},
            {"forced": True},
            {"credit_mode": "organization"},
        ):
            with self.subTest(invalid=invalid):
                response = self.post([self.contact(1), self.contact(2, **invalid)])
                self.assertError(response, 400, "invalid_request")
                self.assertNoImportWrites()
                self.assertFalse(PromotionCreditPolicy.objects.exists())

    def test_event_mode_mixed_adapter_batch_keeps_linked_credit(self) -> None:
        self.configure(mode="event", mapped=True)
        fixture = Path(__file__).with_name("testdata") / "mixed_contact_import.json"
        payload = json.loads(fixture.read_text())
        entries = payload["entries"]
        self.recipient.discordId = entries[0]["target_discord_id"]
        self.recipient.save(update_fields=["discordId"])
        self.promoter.discordId = entries[0]["promoter_discord_id"]
        self.promoter.save(update_fields=["discordId"])
        result = self.imported(entries, body=payload)
        self.assertEqual(
            [row["point"] for row in result["results"]],
            ["credited", "not_applicable"],
        )
        unlinked = self.receipt(2)
        self.assertEqual(unlinked.credit_mode, "event")
        self.assertIsNone(unlinked.event_id)
        self.assertFalse(unlinked.holds_point)
        self.assertIsNone(unlinked.occasion_id)
        self.assertIsNone(unlinked.event_date)
        [credit] = ContributionEntry.objects.nocache().filter(kind="promo_message")
        self.assertEqual(credit.external_contact_id, self.receipt(1).pk)
        self.assertEqual(credit.event_id, self.event.pk)
        self.assertEqual(credit.points, 7)
        replay = self.imported(entries, body=payload)
        self.assertEqual(replay["unchanged"], 2)
        self.assertEqual(
            list(ContributionEntry.objects.nocache().values_list("pk", flat=True)),
            [credit.pk],
        )

    def test_policy_mismatch_returns_stable_conflict_without_observing_replay(
        self,
    ) -> None:
        entry = self.contact()
        self.imported([entry])
        receipt = ExternalPromotionReceipt.objects.get()
        observed = receipt.source_observed_at
        credit_ids = list(
            ContributionEntry.objects.nocache().values_list("pk", flat=True)
        )
        observation_ids = list(
            PromotionImportObservation.objects.values_list("pk", flat=True)
        )
        self.configure(mode="event")
        entry["occasion_id"] = "88"
        for _ in range(2):
            self.assertError(
                self.post([entry, self.contact(2, occasion_id="88")]),
                409,
                "credit_mode_mismatch",
            )
        receipt.refresh_from_db()
        self.assertEqual(receipt.source_observed_at, observed)
        self.assertEqual(ExternalPromotionReceipt.objects.count(), 1)
        self.assertEqual(
            list(ContributionEntry.objects.nocache().values_list("pk", flat=True)),
            credit_ids,
        )
        self.assertEqual(
            list(PromotionImportObservation.objects.values_list("pk", flat=True)),
            observation_ids,
        )

    def test_mismatch_before_first_import_is_not_auth_failure(self) -> None:
        PromotionCreditPolicy.objects.create(organization=self.org, credit_mode="event")
        self.assertError(
            self.post([self.contact(1, occasion_id="88")]), 409, "credit_mode_mismatch"
        )
        self.assertNoImportWrites()

    def test_import_rejects_wrong_guild_grant_org_and_feature(self) -> None:
        self.assertError(
            self.post([self.contact()], guild="770000000000000002"),
            403,
            "binding_mismatch",
        )
        self.assertNoImportWrites()
        read = issue_token(self.org, self.admin, "read", operations=["promotion:read"])
        self.assertError(
            self.post([self.contact()], raw=read.raw), 403, "operation_not_granted"
        )
        self.assertNoImportWrites()
        self.assertError(
            self.post([self.contact()], org=self.other_org), 404, "not_found"
        )
        self.assertNoImportWrites()
        set_org_feature(self.org, FeatureKey.PROMOTION, enabled=False, actor=None)
        self.assertError(self.post([self.contact()]), 403, "feature_locked")
        self.assertNoImportWrites()

    def test_binding_is_resolved_again_under_org_lock(self) -> None:
        self.configure(mode="event")
        entry = self.contact(1, occasion_id="88")
        original = contacts.with_event_mutations

        def configured_first(*args: Any, **kwargs: Any) -> Any:
            self.configure(mode="organization")
            return original(*args, **kwargs)

        with patch.object(contacts, "with_event_mutations", configured_first):
            result = self.imported([entry])
        self.assertEqual(result["credited"], 1)
        self.assertEqual(
            ExternalPromotionReceipt.objects.get().credit_mode, "organization"
        )

    def test_new_event_mapping_under_lock_requires_safe_retry(self) -> None:
        entry = self.contact(1, occasion_id=str(OCCASION))
        original = contacts.with_event_mutations

        def mapped_first(*args: Any, **kwargs: Any) -> Any:
            self.configure(mapped=True)
            return original(*args, **kwargs)

        with patch.object(contacts, "with_event_mutations", mapped_first):
            self.assertError(self.post([entry]), 409, "import_conflict_retry")
        self.assertNoImportWrites()
        self.assertFalse(PromotionCreditPolicy.objects.exists())
        self.assertEqual(self.imported([entry])["credited"], 1)
        self.assertEqual(ExternalPromotionReceipt.objects.get().event_id, self.event.pk)

    def test_revoked_admin_cannot_import_even_with_import_grant(self) -> None:
        self.org.admins.remove(self.admin)
        self.assertError(self.post([self.contact()]), 403, "not_permitted")
        self.assertNoImportWrites()

    def test_adopted_guild_only_stream_imports_with_outbound_disabled(self) -> None:
        connection = self.issued.token.connection
        OrgApiPromotionBinding.objects.create(
            organization=self.org,
            connection=connection,
            guild_id=GUILD,
            credit_mode="organization",
        )
        OrgApiPromotionAdoption.objects.create(
            organization=self.org, connection=connection
        )
        self.assertFalse(connection.promotion_push_enabled)
        with override_settings(
            PROMOTION_SYNC=replace(settings.PROMOTION_SYNC, bindings=())
        ):
            self.assertEqual(self.imported([self.contact()])["credited"], 1)
        self.assertEqual(
            ExternalPromotionReceipt.objects.get().connection_id, connection.pk
        )

    def test_adoption_never_falls_back(self) -> None:
        connection = self.issued.token.connection
        OrgApiPromotionAdoption.objects.create(
            organization=self.org, connection=connection
        )
        self.assertError(self.post([self.contact()]), 403, "binding_missing")
        self.assertNoImportWrites()


@skipUnlessDBFeature("has_select_for_update")
class OrganizationImportReplayRaceTests(_RaceBase):
    def test_simultaneous_source_replays_have_one_live_credit(self) -> None:
        binding = replace(
            settings.PROMOTION_SYNC.bindings[0], credit_mode="organization", events={}
        )
        entry = self.entry(promoter=self.promoter.discordId)
        entry["occasion_id"] = None
        payload = self.payload([entry])
        with override_settings(PROMOTION_SYNC=PromotionSyncConfig(bindings=(binding,))):
            workers = [
                _Worker(lambda: import_contact_receipts(self.org, payload))
                for _ in range(3)
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(WAIT)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertEqual([worker.error for worker in workers], [None, None, None])
        self.assertEqual(
            sorted(worker.result["applied"] for worker in workers), [0, 0, 1]
        )
        self.assertEqual(ExternalPromotionReceipt.objects.count(), 1)
        credits = ContributionEntry.objects.nocache().filter(
            kind="promo_message", voided=False
        )
        self.assertEqual(credits.count(), 1)
        self.assertIsNone(credits.get().event_id)
