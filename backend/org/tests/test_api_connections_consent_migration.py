import re

from django.apps.registry import Apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

BEFORE = [("org", "0043_orgsettings_signup_record_retention_days")]
AFTER = [("org", "0044_destination_consent")]


class DestinationConsentMigrationTests(TransactionTestCase):
    def setUp(self) -> None:
        executor = MigrationExecutor(connection)
        self.latest = executor.loader.graph.leaf_nodes()
        executor.migrate(BEFORE)
        executor.loader.build_graph()
        self.old_apps: Apps = executor.loader.project_state(BEFORE).apps

    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.latest)

    def test_backfills_refs_and_pauses_enabled_outbound(self) -> None:
        Organization = self.old_apps.get_model("org", "Organization")
        Connection = self.old_apps.get_model("org", "OrgApiConnection")
        org = Organization.objects.create(name="Migration consent")
        specs = {
            "push": {"mmr_push_enabled": True},
            "pull": {"mmr_pull_enabled": True, "last_error_code": "old_error"},
            "promotion": {"promotion_push_enabled": True},
            "inbound": {"inbound_enabled": True, "last_error_code": "kept"},
            "disabled": {},
            "archived": {"mmr_push_enabled": True, "archived_at": timezone.now()},
        }
        ids = {
            name: Connection.objects.create(organization=org, name=name, **fields).pk
            for name, fields in specs.items()
        }

        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        new_apps = executor.loader.project_state(AFTER).apps
        Migrated = new_apps.get_model("org", "OrgApiConnection")
        Consent = new_apps.get_model("org", "OrgApiDestinationConsent")

        rows = {name: Migrated.objects.get(pk=pk) for name, pk in ids.items()}
        refs = [row.public_ref for row in rows.values()]
        self.assertEqual(len(set(refs)), len(refs))
        for ref in refs:
            self.assertRegex(ref, re.compile(r"^dfconn_[0-9a-f]{16}$"))
        self.assertEqual({row.outbound_generation for row in rows.values()}, {1})
        self.assertEqual(Consent.objects.count(), 0)
        for name in ("push", "pull", "promotion"):
            self.assertEqual(rows[name].last_error_code, "destination_consent_required")
        self.assertEqual(rows["inbound"].last_error_code, "kept")
        self.assertEqual(rows["disabled"].last_error_code, "")
        self.assertEqual(rows["archived"].last_error_code, "")
        self.assertTrue(rows["push"].mmr_push_enabled)
        self.assertTrue(rows["pull"].mmr_pull_enabled)
        self.assertTrue(rows["promotion"].promotion_push_enabled)
        self.assertTrue(rows["archived"].mmr_push_enabled)
