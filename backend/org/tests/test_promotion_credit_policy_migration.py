from datetime import UTC, date, datetime

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class PromotionCreditPolicyMigrationTest(TransactionTestCase):
    def test_policy_and_mode_backfill_leave_totals_unchanged(self) -> None:
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [("org", "0043_orgsettings_signup_record_retention_days")]
        try:
            executor.migrate(previous)
            apps = executor.loader.project_state(previous).apps
            user = apps.get_model("app", "CustomUser").objects.create(
                username="migration_owner"
            )
            org_model = apps.get_model("org", "Organization")
            org = org_model.objects.create(name="Historic promotion", owner_id=user.pk)
            empty = org_model.objects.create(name="Empty promotion", owner_id=user.pk)
            bound = org_model.objects.create(name="Bound promotion", owner_id=user.pk)
            connection_row = apps.get_model("org", "OrgApiConnection").objects.create(
                organization_id=bound.pk,
                name="Synthetic stream",
            )
            binding = apps.get_model("org", "OrgApiPromotionBinding").objects.create(
                organization_id=bound.pk,
                connection_id=connection_row.pk,
                guild_id="2",
            )
            membership = apps.get_model("org", "OrgUser").objects.create(
                organization_id=org.pk,
                user_id=user.pk,
            )
            receipt_model = apps.get_model("org", "ExternalPromotionReceipt")
            entry_model = apps.get_model("org", "ContributionEntry")
            for number, amount in ((1, 7), (2, 11)):
                receipt = receipt_model.objects.create(
                    organization_id=org.pk,
                    source="contact_log",
                    source_contact_id=number,
                    discord_id=str(100 + number),
                    recorded_at=datetime(2026, 11, 1, tzinfo=UTC),
                    contact_date_ny=date(2026, 11, 1),
                    contact_method="OTHER",
                    contact_reason="GENERAL",
                    occasion_id=1,
                    source_hash="a" * 64,
                )
                entry_model.objects.create(
                    organization_id=org.pk,
                    org_user_id=membership.pk,
                    kind="promo_message",
                    external_contact_id=receipt.pk,
                    points=amount,
                    occurred_at=datetime(2026, 11, 1, tzinfo=UTC),
                )
            before = list(
                entry_model.objects.order_by("pk").values_list(
                    "pk", "points", "voided", "external_contact_id"
                )
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            apps = executor.loader.project_state(latest).apps
            policies = apps.get_model("org", "PromotionCreditPolicy").objects
            self.assertEqual(
                list(
                    policies.values_list("organization_id", "credit_mode", "revision")
                ),
                [(org.pk, "event", 1)],
            )
            self.assertFalse(
                policies.filter(organization_id__in=[empty.pk, bound.pk]).exists()
            )
            self.assertEqual(
                list(
                    apps.get_model(
                        "org", "ExternalPromotionReceipt"
                    ).objects.values_list("credit_mode", flat=True)
                ),
                ["event", "event"],
            )
            self.assertEqual(
                apps.get_model("org", "OrgApiPromotionBinding")
                .objects.get(pk=binding.pk)
                .credit_mode,
                "event",
            )
            after = list(
                apps.get_model("org", "ContributionEntry")
                .objects.order_by("pk")
                .values_list("pk", "points", "voided", "external_contact_id")
            )
            self.assertEqual(after, before)
            self.assertEqual(sum(row[1] for row in after), 18)
        finally:
            MigrationExecutor(connection).migrate(latest)
