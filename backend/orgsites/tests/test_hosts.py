from datetime import timedelta
from typing import Any

from django.db import DatabaseError, connection
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import Organization
from orgsites.hosts import (
    CANONICAL_SITE,
    Site,
    SiteKind,
    is_under_base,
    normalize_host,
    resolve_site,
)
from orgsites.models import OrgSiteLabel
from orgsites.services import release_label, set_label
from orgsites.tests.base import SITE_SETTINGS, OrgSiteTestCase


class NormalizeHostTests(SimpleTestCase):
    def test_table(self) -> None:
        for raw, expected in (
            ("riverside.df.test", "riverside.df.test"),
            ("RiverSide.DF.test", "riverside.df.test"),
            ("riverside.df.test:11443", "riverside.df.test"),
            ("riverside.df.test.", "riverside.df.test"),
            ("riverside.df.test.:443", "riverside.df.test"),
            ("riverside.df.test..", "riverside.df.test."),
            ("river_side.df.test", "river_side.df.test"),
            ("[::1]:8000", "[::1]"),
            ("", ""),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_host(raw), expected)


@override_settings(**SITE_SETTINGS)
class UnderBaseTests(SimpleTestCase):
    def test_table(self) -> None:
        for hostname, expected in (
            ("riverside.df.test", True),
            ("a.b.df.test", True),
            ("df.test", False),
            ("xdf.test", False),
            ("df.test.example", False),
            ("localhost", False),
        ):
            with self.subTest(hostname=hostname):
                self.assertIs(is_under_base(hostname), expected)

    @override_settings(ORG_SITE_BASE_DOMAIN="")
    def test_nothing_is_under_an_empty_base(self) -> None:
        for hostname in ("riverside.df.test", "riverside.", ""):
            self.assertFalse(is_under_base(hostname))


class ResolveSiteTests(OrgSiteTestCase):
    def resolve(self, raw: str) -> Site:
        return resolve_site(normalize_host(raw))

    @override_settings(
        ALLOWED_HOSTS=["localhost", "status.df.test", ".df.test", ".local", "*"]
    )
    def test_canonical_hosts_make_no_query(self) -> None:
        for raw in (
            "df.test",
            "DF.test:443",
            "df.test.",
            "www.df.test",
            "status.df.test",
            "localhost",
            "backend:8000",
            "other.example",
            "xdf.test",
            "box.local",
        ):
            with self.subTest(raw=raw), self.assertNumQueries(0):
                self.assertEqual(self.resolve(raw), CANONICAL_SITE)

    @override_settings(ORG_SITE_BASE_DOMAIN="")
    def test_empty_base_is_always_canonical(self) -> None:
        for raw in ("riverside.df.test", "a.b.df.test", "df.test", ""):
            with self.subTest(raw=raw), self.assertNumQueries(0):
                self.assertEqual(self.resolve(raw), CANONICAL_SITE)

    def test_active_unlocked_label(self) -> None:
        for raw in (
            "riverside.df.test",
            "RIVERSIDE.df.test",
            "riverside.df.test:11443",
            "riverside.df.test.",
        ):
            with self.subTest(raw=raw), self.assertNumQueries(1):
                self.assertEqual(
                    self.resolve(raw),
                    Site(SiteKind.ORG, self.org_a.pk, "riverside"),
                )

    def test_unknown_label(self) -> None:
        for label in ("nobody", "river_side"):
            with self.subTest(label=label), self.assertNumQueries(1):
                self.assertEqual(
                    self.resolve(f"{label}.df.test"), Site(SiteKind.DEAD, label=label)
                )

    def test_deeper_names_are_dead_without_a_query(self) -> None:
        for raw in ("a.riverside.df.test", "www.riverside.df.test", ".df.test"):
            with self.subTest(raw=raw), self.assertNumQueries(0):
                self.assertEqual(self.resolve(raw), Site(SiteKind.DEAD))

    def test_locked_feature(self) -> None:
        set_org_feature(self.org_a, FeatureKey.SUBDOMAIN, enabled=False, actor=None)
        self.assertEqual(
            self.resolve("riverside.df.test"),
            Site(SiteKind.DEAD, self.org_a.pk, "riverside"),
        )

    def test_another_unlocked_feature_does_not_count(self) -> None:
        set_label(self.org_b, "hillcrest", actor=None)
        other = next(key for key in FeatureKey if key != FeatureKey.SUBDOMAIN)
        set_org_feature(self.org_b, other, enabled=True, actor=None)
        self.assertEqual(
            self.resolve("hillcrest.df.test"),
            Site(SiteKind.DEAD, self.org_b.pk, "hillcrest"),
        )

    def test_released_without_replacement(self) -> None:
        release_label(self.org_a, actor=None)
        self.assertEqual(
            self.resolve("riverside.df.test"),
            Site(SiteKind.DEAD, self.org_a.pk, "riverside"),
        )

    def test_released_with_replacement(self) -> None:
        set_label(self.org_a, "river-dota", actor=None)
        with self.assertNumQueries(1):
            self.assertEqual(
                self.resolve("riverside.df.test"),
                Site(SiteKind.DEAD, self.org_a.pk, "riverside", "river-dota"),
            )
        set_org_feature(self.org_a, FeatureKey.SUBDOMAIN, enabled=False, actor=None)
        self.assertEqual(
            self.resolve("riverside.df.test"),
            Site(SiteKind.DEAD, self.org_a.pk, "riverside"),
        )

    def test_label_of_a_deleted_org(self) -> None:
        Organization.objects.get(pk=self.org_a.pk).delete()
        self.assertTrue(OrgSiteLabel.objects.filter(label="riverside").exists())
        self.assertEqual(
            self.resolve("riverside.df.test"), Site(SiteKind.DEAD, label="riverside")
        )

    def test_row_pointing_at_a_missing_org(self) -> None:
        OrgSiteLabel.objects.create(
            label="river-old",
            organization_id=999_999,
            released_at=timezone.now() - timedelta(days=1),
        )
        self.assertEqual(
            self.resolve("river-old.df.test"), Site(SiteKind.DEAD, label="river-old")
        )

    def test_database_errors_propagate(self) -> None:
        def fail(*args: Any) -> None:
            raise DatabaseError("down")

        with connection.execute_wrapper(fail), self.assertRaises(DatabaseError):
            self.resolve("riverside.df.test")
