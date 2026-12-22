from datetime import UTC, datetime, timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

MIGRATION = "0028_live_message_expiry"

GRACE = timedelta(hours=30)
DEFAULT_TTL = timedelta(hours=100)


@override_settings(
    LIVE_MESSAGE_EVENT_GRACE_HOURS=30, LIVE_MESSAGE_DEFAULT_TTL_HOURS=100
)
class LiveMessageExpiryMigrationTest(TransactionTestCase):
    def test_backfill_sets_expiry_for_active_and_blocked_rows(self) -> None:
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [
            parent.key
            for parent in executor.loader.graph.node_map[
                ("discordbot", MIGRATION)
            ].parents
            if parent.key[0] == "discordbot"
        ] + [node for node in latest if node[0] != "discordbot"]
        try:
            executor.migrate(previous)
            apps = executor.loader.project_state(previous).apps
            user = apps.get_model("app", "CustomUser").objects.create(
                username="live_expiry_owner"
            )
            org = apps.get_model("org", "Organization").objects.create(
                name="Live expiry org", owner_id=user.pk
            )
            event_model = apps.get_model("events", "Event")
            scheduled = datetime(2026, 12, 23, 20, 0, tzinfo=UTC)
            ends = datetime(2026, 12, 24, 2, 0, tzinfo=UTC)
            open_event = event_model.objects.create(
                organization_id=org.pk, name="Open", scheduled_at=scheduled
            )
            ended_event = event_model.objects.create(
                organization_id=org.pk,
                name="Ended",
                scheduled_at=scheduled,
                ends_at=ends,
            )
            missing_event_id = ended_event.pk + 1000

            dm_model = apps.get_model("discordbot", "DiscordDM")
            sent = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
            finished = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
            sent_dm = dm_model.objects.create(
                kind="test_notification",
                idempotency_key="live-expiry-sent",
                status="sent",
                sent_at=sent,
            )
            finished_dm = dm_model.objects.create(
                kind="test_notification",
                idempotency_key="live-expiry-finished",
                status="sent",
                finished_at=finished,
            )

            live = apps.get_model("discordbot", "LiveDiscordMessage").objects
            reminder = "event_signup_reminder"
            rows = {
                "a": live.create(
                    renderer=reminder,
                    subject_id=open_event.pk,
                    channel_id="1",
                    message_id="101",
                    state="active",
                ),
                "b": live.create(
                    renderer=reminder,
                    subject_id=ended_event.pk,
                    channel_id="1",
                    message_id="102",
                    state="blocked",
                ),
                "c": live.create(
                    renderer=reminder,
                    subject_id=missing_event_id,
                    channel_id="1",
                    message_id="103",
                    state="active",
                ),
                "d": live.create(
                    renderer=reminder,
                    subject_id=open_event.pk,
                    channel_id="1",
                    message_id="104",
                    state="missing",
                ),
                "e": live.create(
                    renderer=reminder,
                    subject_id=open_event.pk,
                    channel_id="1",
                    message_id="105",
                    state="source_gone",
                ),
                "f": live.create(
                    renderer="legacy_test",
                    subject_id=1,
                    channel_id="1",
                    message_id="106",
                    state="active",
                ),
                "g": live.create(
                    renderer="legacy_test",
                    subject_id=2,
                    channel_id="1",
                    message_id="107",
                    state="active",
                    dm_id=sent_dm.pk,
                ),
                "h": live.create(
                    renderer="legacy_test",
                    subject_id=3,
                    channel_id="1",
                    message_id="108",
                    state="blocked",
                    dm_id=finished_dm.pk,
                ),
            }
            states_before = {key: row.state for key, row in rows.items()}

            before = timezone.now()
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            after = timezone.now()

            apps = executor.loader.project_state(latest).apps
            live = apps.get_model("discordbot", "LiveDiscordMessage").objects
            got = {key: live.get(pk=row.pk) for key, row in rows.items()}

            self.assertEqual(got["a"].expires_at, scheduled + GRACE)
            self.assertEqual(got["b"].expires_at, ends + GRACE)
            self.assertIsNotNone(got["c"].expires_at)
            self.assertLessEqual(before, got["c"].expires_at)
            self.assertLessEqual(got["c"].expires_at, after)
            self.assertIsNone(got["d"].expires_at)
            self.assertIsNone(got["e"].expires_at)
            self.assertIsNotNone(got["f"].expires_at)
            self.assertLessEqual(before + DEFAULT_TTL, got["f"].expires_at)
            self.assertLessEqual(got["f"].expires_at, after + DEFAULT_TTL)
            self.assertEqual(got["g"].expires_at, sent + DEFAULT_TTL)
            self.assertEqual(got["h"].expires_at, finished + DEFAULT_TTL)
            self.assertEqual(
                {key: row.state for key, row in got.items()}, states_before
            )
        finally:
            MigrationExecutor(connection).migrate(latest)
