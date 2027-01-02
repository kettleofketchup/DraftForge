import pkgutil
from importlib import import_module
from typing import ClassVar

from django.test import SimpleTestCase
from django_test_migrations.contrib.unittest_case import MigratorTestCase

from notifications.registry import Channel, get_message_type
from seasons import migrations
from seasons.notices.catalog import CATALOG

APPROVED = "season.team_approved"
# No quiet migration: they shipped with the editor that can turn them off.
FIRST_DM_KEYS: frozenset[str] = frozenset(
    {
        APPROVED,
        "season.team_rejected",
        "season.result_review",
        "season.reschedule_proposed",
    }
)


def stored(*messages: dict[str, object], enabled: bool = True) -> dict[str, object]:
    return {"schema_version": 1, "enabled": enabled, "messages": list(messages)}


class ForwardCase:
    keys: ClassVar[tuple[str, ...]]

    def prepare(self) -> None:
        apps = self.old_state.apps
        league = apps.get_model("league", "League").objects.create(name="League")
        Season = apps.get_model("seasons", "Season")
        entry = {"key": APPROVED, "enabled": True, "custom_text": "Hi {team}"}
        chosen = {"key": self.keys[0], "enabled": True, "custom_text": "Mine"}
        added = [{"key": key, "enabled": False} for key in self.keys]
        broken = {"schema_version": 1, "enabled": True, "messages": "x"}
        cases: dict[str, tuple[str, object, object]] = {
            "running": ("regular_season", stored(), stored(*added)),
            "keeps others": ("playoffs", stored(entry), stored(entry, *added)),
            "already chosen": (
                "registration_open",
                stored(chosen),
                stored(chosen, *added[1:]),
            ),
            "completed": ("completed", stored(), stored(*added)),
            "switch off": (
                "regular_season",
                stored(enabled=False),
                stored(enabled=False),
            ),
            "draft": ("draft", stored(entry), stored(entry)),
            "unreadable": ("regular_season", broken, broken),
            "not an object": ("regular_season", [], []),
        }
        self.expected = {
            Season.objects.create(
                league=league, number=number, status=status, notifications=before
            ).pk: (name, after)
            for number, (name, (status, before, after)) in enumerate(cases.items(), 1)
        }
        self.template_id = (
            apps.get_model("seasons", "SeasonTemplate")
            .objects.create(league=league, name="Standard", notifications=stored(entry))
            .pk
        )
        self.template_config = stored(entry)

    def test_only_running_seasons_get_the_types_switched_off(self) -> None:
        Season = self.new_state.apps.get_model("seasons", "Season")
        for pk, (name, after) in self.expected.items():
            with self.subTest(season=name):
                self.assertEqual(Season.objects.get(pk=pk).notifications, after)
        SeasonTemplate = self.new_state.apps.get_model("seasons", "SeasonTemplate")
        self.assertEqual(
            SeasonTemplate.objects.get(pk=self.template_id).notifications,
            self.template_config,
        )


class ReverseCase:
    keys: ClassVar[tuple[str, ...]]

    def prepare(self) -> None:
        apps = self.old_state.apps
        league = apps.get_model("league", "League").objects.create(name="League")
        self.config = stored(*({"key": key, "enabled": False} for key in self.keys))
        self.season_id = (
            apps.get_model("seasons", "Season")
            .objects.create(
                league=league,
                number=1,
                status="regular_season",
                notifications=self.config,
            )
            .pk
        )

    def test_reverse_removes_nothing(self) -> None:
        Season = self.new_state.apps.get_model("seasons", "Season")
        self.assertEqual(
            Season.objects.get(pk=self.season_id).notifications, self.config
        )


ROSTER_OLD = ("seasons", "0004_notifications")
ROSTER_NEW = ("seasons", "0005_quiet_roster_messages")
ROSTER_KEYS = (
    "season.reschedule_declined",
    "season.roster_added",
    "season.roster_removed",
)


class RosterMessagesForwardTest(ForwardCase, MigratorTestCase):
    migrate_from = ROSTER_OLD
    migrate_to = ROSTER_NEW
    keys = ROSTER_KEYS


class RosterMessagesReverseTest(ReverseCase, MigratorTestCase):
    migrate_from = ROSTER_NEW
    migrate_to = ROSTER_OLD
    keys = ROSTER_KEYS


MOVED_NEW = ("seasons", "0006_quiet_match_time_changed")
MOVED_KEYS = ("season.match_time_changed",)


class MatchTimeChangedForwardTest(ForwardCase, MigratorTestCase):
    migrate_from = ROSTER_NEW
    migrate_to = MOVED_NEW
    keys = MOVED_KEYS


class MatchTimeChangedReverseTest(ReverseCase, MigratorTestCase):
    migrate_from = MOVED_NEW
    migrate_to = ROSTER_NEW
    keys = MOVED_KEYS


REMINDER_NEW = ("seasons", "0007_quiet_match_reminder")
REMINDER_KEYS = ("season.match_reminder",)


class MatchReminderForwardTest(ForwardCase, MigratorTestCase):
    migrate_from = MOVED_NEW
    migrate_to = REMINDER_NEW
    keys = REMINDER_KEYS


class MatchReminderReverseTest(ReverseCase, MigratorTestCase):
    migrate_from = REMINDER_NEW
    migrate_to = MOVED_NEW
    keys = REMINDER_KEYS


class QuietGuardTest(SimpleTestCase):
    def test_every_later_dm_type_is_off_in_running_seasons(self) -> None:
        quiet: set[str] = set()
        for module in pkgutil.iter_modules(migrations.__path__):
            migration = import_module(f"{migrations.__name__}.{module.name}")
            quiet.update(getattr(migration, "QUIET_KEYS", ()))
        dm_keys = {
            spec.key
            for spec in CATALOG
            if Channel.DM in get_message_type(spec.key).channels
        }
        self.assertEqual(dm_keys - FIRST_DM_KEYS - quiet, set())
        self.assertEqual(quiet - dm_keys, set())
