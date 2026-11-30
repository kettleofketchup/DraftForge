from celery import Task
from django.test import SimpleTestCase

from events import tasks
from events.tasks import logging as task_logging

EXPECTED_TASKS = frozenset(
    {
        "generate_upcoming_events",
        "cleanup_stale_events",
        "open_scheduled_signups",
        "sync_discord_events",
        "send_event_announcement",
        "send_attendance_reminder",
        "send_profile_reminder",
        "send_start_mention",
        "send_signup_update",
        "send_new_event_notification",
        "create_discord_scheduled_event",
        "delete_discord_scheduled_event",
        "sync_discord_event_signups",
        "mark_interested_discord_event",
        "fire_event_reminder",
        "check_event_reminders",
        "send_subscriber_notifications",
        "purge_expired_signup_records",
    }
)


class TaskImportTests(SimpleTestCase):
    def test_task_names_and_modules_stay_stable(self) -> None:
        defined = {
            name
            for name, obj in vars(tasks).items()
            if isinstance(obj, Task) and obj.__module__ == "events.tasks"
        }
        self.assertFalse(EXPECTED_TASKS - defined)
        for name in EXPECTED_TASKS:
            task = getattr(tasks, name)
            with self.subTest(name=name):
                self.assertEqual(task.name, f"events.tasks.{name}")
                self.assertEqual(task.run.__module__, "events.tasks")

    def test_helper_imports_share_implementation(self) -> None:
        for name in (
            "_celery_bookend_fields",
            "_run_with_bookends",
            "_skip_signup_list_unavailable",
        ):
            with self.subTest(name=name):
                self.assertIs(getattr(tasks, name), getattr(task_logging, name))
