import subprocess
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any, get_args
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from pydantic import ValidationError as PydanticValidationError
from rest_framework.exceptions import ValidationError
from structlog.testing import capture_logs

from notifications.registry import MessageKey
from seasons import errors
from seasons.models import Season, SeasonNotice, SeasonTemplate
from seasons.notices.catalog import CATALOG, spec_for
from seasons.notices.config import (
    normalize_config,
    post_channel,
    resolve_config,
    sends_dm,
)
from seasons.notices.schemas import (
    CUSTOM_TEXT_MAX,
    MessageConfig,
    NotificationConfig,
    default_notifications,
    disabled_notifications,
)
from seasons.tests.fixtures import make_org_league, make_season
from seasons.types import SeasonMessageKeyLiteral

BACKEND_DIR = Path(__file__).resolve().parents[2]
CATALOG_KEYS = [spec.key for spec in CATALOG]
APPROVED = "season.team_approved"
REJECTED = "season.team_rejected"
REVIEW = "season.result_review"
PROPOSED = "season.reschedule_proposed"
CHANGED = "season.match_time_changed"
REMINDER = "season.match_reminder"
CHANNEL = "100000000000000001"
ROLE = "200000000000000001"


def stored(*messages: object, **fields: object) -> dict[str, object]:
    return {
        "schema_version": 1,
        "enabled": True,
        "messages": list(messages),
        **fields,
    }


def write(payload: dict[str, Any]) -> NotificationConfig:
    try:
        data = NotificationConfig.model_validate(payload)
    except PydanticValidationError as exc:
        raise errors.from_pydantic(exc) from exc
    return normalize_config(data)


def message_of(config: NotificationConfig, key: str) -> MessageConfig:
    return next(message for message in config.messages if message.key == key)


class CatalogTest(SimpleTestCase):
    def test_every_layer_names_the_same_messages(self) -> None:
        self.assertEqual(CATALOG_KEYS, list(get_args(SeasonMessageKeyLiteral)))
        self.assertEqual(
            CATALOG_KEYS, [k.value for k in MessageKey if k.startswith("season.")]
        )

    def test_specs_describe_their_own_message(self) -> None:
        for spec in CATALOG:
            with self.subTest(key=spec.key):
                self.assertIs(spec_for(spec.key), spec)
                self.assertEqual(spec.default.key, spec.key)
                hours = 24 if sends_dm(spec.default) else 6
                self.assertEqual(spec.expires_after, timedelta(hours=hours))

    def test_unknown_key_raises(self) -> None:
        with self.assertRaises(KeyError):
            spec_for("season.nope")

    def test_schemas_and_catalog_load_without_django(self) -> None:
        code = (
            "import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import seasons.notices.catalog, seasons.notices.schemas\n"
            "print(sorted(m for m in sys.modules if m.split('.')[0] == 'django'))"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-c", code, str(BACKEND_DIR)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "[]")


class ResolveConfigTest(SimpleTestCase):
    def assert_everything_off(self, value: object) -> None:
        with capture_logs() as logs:
            config = resolve_config(value)
        self.assertFalse(config.enabled)
        self.assertEqual([m.key for m in config.messages], CATALOG_KEYS)
        self.assertEqual([entry["log_level"] for entry in logs], ["error"])

    def test_defaults_turn_every_message_on(self) -> None:
        config = resolve_config(default_notifications())
        self.assertTrue(config.enabled)
        self.assertEqual([m.key for m in config.messages], CATALOG_KEYS)
        self.assertTrue(all(m.enabled for m in config.messages))

    def test_disabled_stays_disabled(self) -> None:
        with capture_logs() as logs:
            self.assertFalse(resolve_config(disabled_notifications()).enabled)
        self.assertEqual(logs, [])

    def test_stored_entries_win_and_come_back_in_catalogue_order(self) -> None:
        config = resolve_config(
            stored(
                {"key": PROPOSED, "enabled": False, "custom_text": ""},
                {"key": APPROVED, "enabled": True, "custom_text": "Welcome {team}"},
            )
        )
        self.assertEqual([m.key for m in config.messages], CATALOG_KEYS)
        by_key = {m.key: m for m in config.messages}
        self.assertFalse(by_key[PROPOSED].enabled)
        self.assertEqual(by_key[APPROVED].custom_text, "Welcome {team}")
        self.assertEqual(by_key[REVIEW], spec_for(REVIEW).default)

    def test_unknown_message_is_dropped(self) -> None:
        config = resolve_config(stored({"key": "season.from_the_future", "x": 1}))
        self.assertTrue(config.enabled)
        self.assertEqual([m.key for m in config.messages], CATALOG_KEYS)

    def test_broken_entry_is_off_and_the_rest_survive(self) -> None:
        for broken in (
            {"key": APPROVED, "enabled": "yes"},
            {"key": APPROVED, "custom_text": "x" * (CUSTOM_TEXT_MAX + 1)},
            {"key": APPROVED, "surprise": 1},
        ):
            with self.subTest(broken=broken), capture_logs() as logs:
                config = resolve_config(
                    stored(broken, {"key": REJECTED, "custom_text": "Sorry {team}"})
                )
                by_key = {m.key: m for m in config.messages}
                self.assertEqual(
                    by_key[APPROVED], MessageConfig(key=APPROVED, enabled=False)
                )
                self.assertEqual(by_key[REJECTED].custom_text, "Sorry {team}")
                self.assertTrue(config.enabled)
                self.assertEqual(
                    [(e["log_level"], e["message_key"]) for e in logs],
                    [("error", APPROVED)],
                )

    def test_missing_recipients_are_the_default_of_the_type(self) -> None:
        for name, entry, expected in (
            ("no entry", {"key": APPROVED}, "roster"),
            ("null", {"key": CHANGED, "recipients": None}, "roster"),
            ("left out", {"key": CHANGED, "enabled": False}, "roster"),
            ("chosen", {"key": CHANGED, "recipients": "captains"}, "captains"),
        ):
            with self.subTest(name):
                config = resolve_config(stored(entry))
                by_key = {m.key: m for m in config.messages}
                self.assertEqual(by_key[CHANGED].recipients, expected)
                self.assertIsNone(by_key[APPROVED].recipients)
                self.assertEqual(
                    by_key[entry["key"]].enabled, entry.get("enabled", True)
                )

    def test_missing_lead_times_are_the_default_of_the_type(self) -> None:
        for name, entry, expected in (
            ("no entry", {"key": APPROVED}, [1440]),
            ("null", {"key": REMINDER, "lead_minutes": None}, [1440]),
            ("chosen", {"key": REMINDER, "lead_minutes": [60, 180]}, [180, 60]),
        ):
            with self.subTest(name):
                by_key = {m.key: m for m in resolve_config(stored(entry)).messages}
                self.assertEqual(by_key[REMINDER].lead_minutes, expected)
                self.assertEqual(by_key[REMINDER].recipients, "roster")
                self.assertIsNone(by_key[CHANGED].lead_minutes)

    def test_config_from_before_channels_reads_the_same(self) -> None:
        before = {"key": REMINDER, "recipients": "captains", "lead_minutes": [60]}
        config = resolve_config(stored(before))
        self.assertIsNone(config.channel_id)
        message = message_of(config, REMINDER)
        self.assertEqual(
            message, MessageConfig.model_validate({**before, "delivery": "dm"})
        )
        self.assertTrue(sends_dm(message))
        self.assertIsNone(post_channel(config, message))

    def test_delivery_decides_what_is_sent(self) -> None:
        other = "100000000000000002"
        for delivery, own, dm, channel in (
            ("dm", CHANNEL, True, None),
            ("channel", CHANNEL, False, CHANNEL),
            ("channel", None, False, other),
            ("both", CHANNEL, True, CHANNEL),
            ("both", None, True, other),
        ):
            with self.subTest(delivery=delivery, own=own):
                entry = {"key": REMINDER, "delivery": delivery, "channel_id": own}
                config = resolve_config(stored(entry, channel_id=other))
                message = message_of(config, REMINDER)
                self.assertEqual(
                    (sends_dm(message), post_channel(config, message)), (dm, channel)
                )
        approved = resolve_config(stored(channel_id=other)).messages[0]
        self.assertTrue(sends_dm(approved))

    def test_type_that_only_posts(self) -> None:
        spec = replace(spec_for(APPROVED), options=("channel", "role", "text"))
        message = MessageConfig(key=APPROVED)
        with patch("seasons.notices.config.spec_for", return_value=spec):
            self.assertFalse(sends_dm(message))
            config = NotificationConfig(channel_id=CHANNEL)
            self.assertEqual(post_channel(config, message), CHANNEL)

    def test_repeated_entry_is_off(self) -> None:
        with capture_logs() as logs:
            config = resolve_config(stored({"key": APPROVED}, {"key": APPROVED}))
        self.assertFalse(config.messages[0].enabled)
        self.assertEqual(len(logs), 1)

    def test_unreadable_config_is_off(self) -> None:
        for value in (
            {"schema_version": 2},
            {},
            None,
            [],
            "x",
            stored(enabled="yes"),
            stored(surprise=1),
            {**stored(), "messages": {"key": APPROVED}},
            stored("x"),
            stored({"enabled": False}),
        ):
            with self.subTest(value=value):
                self.assert_everything_off(value)


class NormalizeConfigTest(SimpleTestCase):
    def assert_refused(
        self, payload: dict[str, Any], code: str = errors.INVALID_REQUEST
    ) -> None:
        with self.assertRaises(ValidationError) as caught:
            write(payload)
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.detail["code"], code)

    def test_strict_writes(self) -> None:
        for payload in (
            stored(surprise=1),
            stored({"key": APPROVED, "surprise": 1}),
            stored({"key": "season.nope"}),
            stored({"key": APPROVED, "recipients": "captains"}),
            stored({"key": CHANGED, "recipients": "everyone"}),
            stored({"key": CHANGED, "lead_minutes": [60]}),
            stored({"key": CHANGED, "delivery": "dm"}),
            stored({"key": CHANGED, "channel_id": CHANNEL}),
            stored({"key": APPROVED, "mention_role_id": ROLE}),
            stored({"key": REMINDER, "delivery": "email"}),
            stored({"key": REMINDER, "channel_id": int(CHANNEL)}),
            stored({"key": REMINDER, "channel_id": "1" * 16}),
            stored({"key": REMINDER, "mention_role_id": "1" * 21}),
            stored({"key": REMINDER, "mention_role_id": f"{ROLE}\n"}),
            stored(channel_id="general"),
            stored({"key": APPROVED}, {"key": APPROVED}),
            stored(enabled=1),
            stored(schema_version=2),
        ):
            with self.subTest(payload=payload):
                self.assert_refused(payload)

    def test_refused_custom_text(self) -> None:
        for key, text in (
            (APPROVED, "{nope}"),
            (APPROVED, "{match}"),
            (APPROVED, "{team"),
            (APPROVED, "team}"),
            (APPROVED, "{}"),
            (APPROVED, "{{team}}"),
            (APPROVED, "{team.name}"),
            (APPROVED, "{team!r}"),
            (REVIEW, "{old_time}"),
        ):
            with self.subTest(key=key, text=text):
                self.assert_refused(stored({"key": key, "custom_text": text}))

    def test_recipients_are_stored_as_sent(self) -> None:
        for key, recipients in (
            (CHANGED, "captains"),
            (CHANGED, "roster"),
            (CHANGED, None),
            (APPROVED, None),
        ):
            with self.subTest(key=key, recipients=recipients):
                config = write(stored({"key": key, "recipients": recipients}))
                self.assertEqual(config.messages[0].recipients, recipients)

    def test_lead_times_are_sorted_and_limited(self) -> None:
        for leads, kept in (
            ([60, 1440], [1440, 60]),
            ([15], [15]),
            ([10080, 180, 20], [10080, 180, 20]),
            (None, None),
        ):
            with self.subTest(leads=leads):
                config = write(stored({"key": REMINDER, "lead_minutes": leads}))
                self.assertEqual(config.messages[0].lead_minutes, kept)
        for leads in (
            [],
            [14],
            [10],
            [17],
            [10085],
            [60, 60],
            [15, 30, 60, 120],
            ["60"],
            [60.0],
            60,
        ):
            with self.subTest(leads=leads):
                self.assert_refused(stored({"key": REMINDER, "lead_minutes": leads}))

    def test_options_the_delivery_does_not_use_are_cleared(self) -> None:
        chosen = {
            "recipients": "captains",
            "channel_id": CHANNEL,
            "mention_role_id": ROLE,
        }
        for delivery, kept in (
            ("dm", {"recipients"}),
            (None, {"recipients"}),
            ("channel", {"channel_id", "mention_role_id"}),
            ("both", set(chosen)),
        ):
            with self.subTest(delivery=delivery):
                sent = {"key": REMINDER, "delivery": delivery, **chosen}
                (message,) = write(stored(sent, channel_id=CHANNEL)).messages
                self.assertEqual(
                    {name: getattr(message, name) for name in chosen},
                    {n: v if n in kept else None for n, v in chosen.items()},
                )

    def test_custom_text_length(self) -> None:
        longest = "x" * CUSTOM_TEXT_MAX
        config = write(stored({"key": APPROVED, "custom_text": longest}))
        self.assertEqual(config.messages[0].custom_text, longest)
        self.assert_refused(
            stored({"key": APPROVED, "custom_text": longest + "x"}), errors.TOO_LONG
        )

    def test_every_documented_placeholder_is_accepted(self) -> None:
        reschedule = {
            "season",
            "league",
            "match",
            "match_time",
            "round",
            "old_time",
            "new_time",
        }
        expected = {
            APPROVED: {"season", "league", "team"},
            REJECTED: {"season", "league", "team"},
            REVIEW: {"season", "league", "match", "match_time", "round"},
            PROPOSED: reschedule,
            "season.reschedule_declined": reschedule,
            CHANGED: reschedule,
            "season.roster_added": {"season", "league", "team"},
            "season.roster_removed": {"season", "league", "team"},
            REMINDER: {"season", "league", "match", "match_time", "round"},
            "season.registration_open": {"season", "league", "registration_closes"},
            "season.round_posted": {"season", "league", "round"},
            "season.results_posted": {
                "season",
                "league",
                "match",
                "match_time",
                "round",
                "result",
            },
            "season.bracket_posted": {"season", "league"},
            "season.champion_posted": {"season", "league", "champion"},
        }
        self.assertEqual({s.key: set(s.placeholders) for s in CATALOG}, expected)
        for spec in CATALOG:
            text = " ".join(f"{{{name}}}" for name in spec.placeholders)
            with self.subTest(key=spec.key):
                config = write(stored({"key": spec.key, "custom_text": text}))
                self.assertEqual(config.messages[0].custom_text, text)

    def test_messages_are_stored_in_catalogue_order(self) -> None:
        config = write(stored({"key": PROPOSED}, {"key": APPROVED, "enabled": False}))
        self.assertEqual([m.key for m in config.messages], [APPROVED, PROPOSED])
        resolved = resolve_config(config.model_dump(mode="json"))
        self.assertFalse(resolved.messages[0].enabled)


class NotificationColumnTest(TestCase):
    def test_new_rows_start_with_messages_on(self) -> None:
        _, league = make_org_league()
        season = Season.objects.create(league=league, number=1)
        template = SeasonTemplate.objects.create(league=league, name="Standard")
        for obj in (season, template):
            with self.subTest(model=type(obj).__name__):
                obj.refresh_from_db()
                self.assertEqual(obj.notifications, default_notifications())

    def test_fixture_seasons_are_silent(self) -> None:
        _, league = make_org_league()
        self.assertEqual(make_season(league).notifications, disabled_notifications())
        loud = make_season(league, notifications=default_notifications())
        self.assertEqual(loud.notifications, default_notifications())


class SeasonNoticeTest(TestCase):
    def setUp(self) -> None:
        _, league = make_org_league()
        self.season = make_season(league)

    def _create(self) -> SeasonNotice:
        return SeasonNotice.objects.create(
            season=self.season,
            message_key=APPROVED,
            key=f"{APPROVED}:1:1",
            expires_at=timezone.now() + timedelta(hours=24),
        )

    def test_a_new_notice_is_due_and_unclaimed(self) -> None:
        notice = self._create()
        notice.refresh_from_db()
        self.assertEqual(notice.status, "pending")
        self.assertEqual(notice.channel_state, "none")
        self.assertFalse(notice.dm_done)
        self.assertEqual(notice.attempts, 0)
        self.assertLessEqual(notice.next_attempt_at, timezone.now())
        self.assertIsNone(notice.lease_until)
        self.assertEqual(notice.facts, {})

    def test_a_fact_is_recorded_once(self) -> None:
        self._create()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self._create()

    def test_deleting_the_season_deletes_its_notices(self) -> None:
        self._create()
        self.season.delete()
        self.assertFalse(SeasonNotice.objects.exists())
