import ast
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from common.internal_client.transport import InternalAPIUnavailable
from discordbot import tasks
from lobby.tests.test_beat_schedule import CONFIG, beat_schedule

KEY = "expire-live-discord-messages"


def beat_options(filename: str, key: str) -> dict:
    tree = ast.parse((CONFIG / filename).read_text())
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "_beat_schedule"
        ):
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and k.value == key:
                    entry = ast.literal_eval(v)
                    return entry["options"]
    raise AssertionError(f"no {key} in {filename}")


class ExpireLiveMessagesTaskTests(SimpleTestCase):
    def test_task_returns_swept_count(self) -> None:
        with patch("discordbot.tasks.expire_edits", return_value=4) as expire:
            self.assertEqual(tasks.expire_live_messages(), 4)
        expire.assert_called_once_with()

    @override_settings(DISCORD_BOT_TOKEN="")
    def test_task_logs_and_swallows_internal_api_outage(self) -> None:
        with (
            patch(
                "discordbot.tasks.expire_edits",
                side_effect=InternalAPIUnavailable("down"),
            ),
            patch("discordbot.tasks.log") as log,
        ):
            self.assertEqual(tasks.expire_live_messages(), 0)
        log.warning.assert_called_once()
        args, kwargs = log.warning.call_args
        self.assertEqual(args[0], "live_message_expiry_internal_api_unavailable")
        self.assertEqual(kwargs["system"], "discord")
        self.assertEqual(kwargs["subsystem"], "live_messages")

    def test_expiry_sweep_is_in_both_beat_schedules(self) -> None:
        for filename in ("celery.py", "celery_light.py"):
            with self.subTest(filename=filename):
                entry = beat_schedule(filename)[KEY]
                self.assertEqual(entry["task"], "discordbot.tasks.expire_live_messages")
                self.assertEqual(entry["schedule"], 300.0)
                self.assertEqual(beat_options(filename, KEY), {"expires": 300})
