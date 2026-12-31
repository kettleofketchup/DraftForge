import json
from typing import Any
from unittest import mock

from django.conf import settings
from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from app.models import CustomUser
from org.models import Organization, OrgLog, OrgTheme
from org.theme import service
from org.theme.schemas import OrgThemeConfig, OrgThemeUpdate
from org.theme.service import clear_org_theme, get_org_theme, set_org_theme
from user.tests.test_cacheops_integration import _redis_reachable


def config(**fields: Any) -> dict[str, Any]:
    return OrgThemeConfig(**{"base": "neon", **fields}).model_dump()


class OrgThemeServiceTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Theme Org")
        self.other_org = Organization.objects.create(name="Other Theme Org")
        self.actor = CustomUser.objects.create_user(username="theme_admin")

    def _set(self, **fields: Any) -> OrgThemeConfig:
        return set_org_theme(
            self.org,
            actor=self.actor,
            config=OrgThemeUpdate(**{"base": "neon", **fields}),
        )

    def _row(self) -> OrgTheme:
        return OrgTheme.objects.nocache().get(organization=self.org)

    def _logs(self) -> list[OrgLog]:
        return list(OrgLog.objects.filter(organization=self.org).order_by("pk"))

    def test_cacheops_registered(self) -> None:
        self.assertEqual(
            settings.CACHEOPS["org.orgtheme"], {"ops": "all", "timeout": 60 * 60}
        )

    def test_read_creates_no_row(self) -> None:
        self.assertIsNone(get_org_theme(self.org.pk))
        self.assertFalse(OrgTheme.objects.nocache().exists())

    def test_set_creates_then_replaces(self) -> None:
        created = self._set(base="aegis", primary="#C2410C", radius="small")
        self.assertIsInstance(created, OrgThemeConfig)
        self.assertEqual(
            self._row().config,
            config(base="aegis", primary="#c2410c", radius="small"),
        )
        first_pk = self._row().pk

        self._set(base="tidal", accent="#112233")
        self.assertEqual(self._row().pk, first_pk)
        self.assertEqual(self._row().config, config(base="tidal", accent="#112233"))
        self.assertFalse(
            OrgTheme.objects.nocache().filter(organization=self.other_org).exists()
        )

    def test_set_audits_the_changed_fields(self) -> None:
        self._set(base="aegis", primary="#c2410c")
        self._set(base="aegis", accent="#112233")
        logs = self._logs()
        self.assertEqual([log.action for log in logs], ["update", "update"])
        self.assertEqual([log.actor for log in logs], [self.actor, self.actor])
        self.assertEqual(
            [log.details for log in logs],
            [
                {"area": "theme", "changed_fields": ["base", "primary"]},
                {"area": "theme", "changed_fields": ["primary", "accent"]},
            ],
        )

    def test_set_logs_after_commit(self) -> None:
        with mock.patch.object(service, "log") as log:
            with self.captureOnCommitCallbacks() as callbacks:
                self._set(base="aegis")
            log.info.assert_not_called()
            for callback in callbacks:
                callback()
        log.info.assert_called_once_with(
            "org_theme_updated",
            system="org",
            subsystem="theme",
            org_id=self.org.pk,
            actor_id=self.actor.pk,
            changed_fields=["base"],
            base="aegis",
        )

    def test_identical_save_writes_nothing(self) -> None:
        self._set(base="aegis", primary="#c2410c")
        before = self._row().updated_at
        returned = self._set(base="aegis", primary="#C2410C")
        self.assertEqual(returned.model_dump(), config(base="aegis", primary="#c2410c"))
        self.assertEqual(self._row().updated_at, before)
        self.assertEqual(len(self._logs()), 1)

    def test_set_replaces_unreadable_json(self) -> None:
        OrgTheme.objects.create(organization=self.org, config=["junk"])
        self._set(base="slate")
        self.assertEqual(self._row().config, config(base="slate"))

    def test_clear_deletes_and_audits(self) -> None:
        self._set(base="aegis", radius="small")
        clear_org_theme(self.org, actor=self.actor)
        self.assertFalse(OrgTheme.objects.nocache().exists())
        self.assertIsNone(get_org_theme(self.org.pk))
        self.assertEqual(
            self._logs()[-1].details,
            {"area": "theme", "changed_fields": ["base", "radius"]},
        )
        self.assertEqual(self._logs()[-1].actor, self.actor)

    def test_clear_without_a_row_is_a_noop(self) -> None:
        clear_org_theme(self.org, actor=self.actor)
        self.assertEqual(self._logs(), [])

    def test_invalid_stored_json_reads_as_no_theme(self) -> None:
        OrgTheme.objects.create(
            organization=self.org, config={"base": "slate", "primary": "url(x)"}
        )
        with mock.patch.object(service, "log") as log:
            self.assertIsNone(get_org_theme(self.org.pk))
        log.warning.assert_called_once_with(
            "org_theme_invalid",
            system="org",
            subsystem="theme",
            org_id=self.org.pk,
            fields=["primary"],
        )

    def test_unknown_stored_key_keeps_the_rest(self) -> None:
        OrgTheme.objects.create(
            organization=self.org, config={"base": "slate", "from_the_future": 1}
        )
        theme = get_org_theme(self.org.pk)
        assert theme is not None
        self.assertEqual(theme.model_dump(), config(base="slate"))


class OrgThemeCacheTests(TransactionTestCase):
    """Needs real commits: cacheops is bypassed once a transaction has written."""

    def setUp(self) -> None:
        if not _redis_reachable():
            self.skipTest("Cacheops Redis not reachable")
        self.org = Organization.objects.create(name="Cached Theme Org")

    def _set(self, base: str) -> None:
        set_org_theme(self.org, actor=None, config=OrgThemeUpdate(base=base))

    def _base(self) -> str | None:
        theme = get_org_theme(self.org.pk)
        return theme.base if theme else None

    def _prime(self, expected: str | None) -> None:
        self.assertEqual(self._base(), expected)
        with self.assertNumQueries(0):
            self.assertEqual(self._base(), expected)

    def _raw_insert(self, base: str) -> None:
        now = timezone.now()
        with connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO {OrgTheme._meta.db_table} "
                "(organization_id, config, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s)",
                [self.org.pk, json.dumps(config(base=base)), now, now],
            )

    def _raw_update(self, base: str) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE {OrgTheme._meta.db_table} SET config = %s "
                "WHERE organization_id = %s",
                [json.dumps(config(base=base)), self.org.pk],
            )

    def _stored_base(self) -> str:
        return OrgTheme.objects.nocache().get(organization=self.org).config["base"]

    def test_set_survives_a_cached_missing_row(self) -> None:
        self._prime(None)
        self._raw_insert("aegis")
        self.assertIsNone(self._base())
        self._set("tidal")
        self.assertEqual(self._stored_base(), "tidal")
        self.assertEqual(self._base(), "tidal")

    def test_set_is_not_skipped_by_a_stale_cached_row(self) -> None:
        self._set("aegis")
        self._prime("aegis")
        self._raw_update("slate")
        self.assertEqual(self._base(), "aegis")
        self._set("aegis")
        self.assertEqual(self._stored_base(), "aegis")

    def test_clear_is_not_skipped_by_a_cached_missing_row(self) -> None:
        self._prime(None)
        self._raw_insert("aegis")
        self.assertIsNone(self._base())
        clear_org_theme(self.org, actor=None)
        self.assertFalse(OrgTheme.objects.nocache().exists())

    def test_first_save_is_visible(self) -> None:
        self._prime(None)
        self._set("aegis")
        self.assertEqual(self._base(), "aegis")

    def test_replace_is_visible(self) -> None:
        self._set("aegis")
        self._prime("aegis")
        self._set("slate")
        self.assertEqual(self._base(), "slate")

    def test_delete_is_visible(self) -> None:
        self._set("aegis")
        self._prime("aegis")
        clear_org_theme(self.org, actor=None)
        self.assertIsNone(self._base())
