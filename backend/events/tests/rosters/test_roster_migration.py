from datetime import UTC, datetime
from typing import Any

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("events", "0055_proof_requirements")]
AFTER = [("events", "0057_rosters_data")]

STATUSES = [
    ("rsvp", None),
    ("pending_approval", None),
    ("approved", None),
    ("confirmed", None),
    ("waitlisted", 2),
    ("waitlisted", 1),
    ("tentative", None),
    ("cancelled", None),
    ("rejected", None),
    ("dropped", None),
]


class RosterDataMigrationTest(TransactionTestCase):
    def _migrate(self, target: list[tuple[str, str]]) -> Any:
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def test_forward_maps_statuses_and_reverse_runs(self) -> None:
        try:
            apps = self._migrate(BEFORE)
            user_model = apps.get_model("app", "CustomUser")
            org = apps.get_model("org", "Organization").objects.create(
                name="Roster migration org"
            )
            event_model = apps.get_model("events", "Event")
            capped = event_model.objects.create(
                organization_id=org.pk,
                name="Capped",
                scheduled_at=datetime(2026, 12, 1, tzinfo=UTC),
                max_players=8,
            )
            open_event = event_model.objects.create(
                organization_id=org.pk,
                name="Unlimited",
                scheduled_at=datetime(2026, 12, 2, tzinfo=UTC),
            )
            signup_model = apps.get_model("events", "EventSignup")
            seeded: dict[int, str] = {}
            for index, (status, position) in enumerate(STATUSES):
                user = user_model.objects.create(username=f"roster_mig_{index}")
                signup = signup_model.objects.create(
                    event_id=capped.pk,
                    user_id=user.pk,
                    status=status,
                    waitlist_position=position,
                    line_seq=index + 1,
                    commitment="main",
                )
                seeded[signup.pk] = status

            apps = self._migrate(AFTER)
            rosters = apps.get_model("events", "EventRoster").objects
            self.assertEqual(
                sorted(rosters.values_list("event_id", "key", "name", "capacity")),
                [
                    (capped.pk, "main", "Main", 8),
                    (open_event.pk, "main", "Main", None),
                ],
            )
            main = rosters.get(event_id=capped.pk)
            rows = {
                row["pk"]: row
                for row in apps.get_model("events", "EventSignup").objects.values(
                    "pk",
                    "roster_id",
                    "placement",
                    "fill_tier",
                    "commitment",
                    "waitlist_position",
                )
            }
            expected = {
                "rsvp": (main.pk, "main", None, "main"),
                "pending_approval": (main.pk, "main", None, "main"),
                "approved": (main.pk, "main", None, "main"),
                "confirmed": (main.pk, "main", None, "main"),
                "waitlisted": (main.pk, "fill", 0, "main"),
                "tentative": (None, "none", None, "maybe"),
                "cancelled": (None, "none", None, "main"),
                "rejected": (None, "none", None, "main"),
                "dropped": (None, "none", None, "main"),
            }
            for pk, status in seeded.items():
                row = rows[pk]
                with self.subTest(status=status):
                    self.assertEqual(
                        (
                            row["roster_id"],
                            row["placement"],
                            row["fill_tier"],
                            row["commitment"],
                        ),
                        expected[status],
                    )
            fill_order = [
                row["waitlist_position"]
                for row in sorted(
                    rows.values(), key=lambda r: r["waitlist_position"] or 0
                )
                if row["placement"] == "fill"
            ]
            self.assertEqual(fill_order, [1, 2])

            apps = self._migrate(BEFORE)
            self.assertEqual(
                apps.get_model("events", "EventSignup").objects.count(), len(STATUSES)
            )
            apps = self._migrate(AFTER)
            self.assertEqual(apps.get_model("events", "EventRoster").objects.count(), 2)
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
