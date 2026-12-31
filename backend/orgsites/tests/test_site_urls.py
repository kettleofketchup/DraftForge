from django.test import SimpleTestCase, override_settings

from orgsites.site_urls import canonical_hosts, canonical_url, site_root_url


class SiteUrlTests(SimpleTestCase):
    @override_settings(
        SITE_URL="https://localhost:11443", ORG_SITE_BASE_DOMAIN="localhost"
    )
    def test_site_root_keeps_the_scheme_and_port(self) -> None:
        self.assertEqual(
            site_root_url("riverside"), "https://riverside.localhost:11443/"
        )

    @override_settings(SITE_URL="https://df.test", ORG_SITE_BASE_DOMAIN="df.test")
    def test_site_root_without_a_port(self) -> None:
        self.assertEqual(site_root_url("riverside"), "https://riverside.df.test/")

    def test_canonical_url(self) -> None:
        for site_url in ("https://df.test", "https://df.test/"):
            with self.subTest(site_url=site_url), override_settings(SITE_URL=site_url):
                self.assertEqual(canonical_url(), "https://df.test/")
                self.assertEqual(
                    canonical_url("/organizations/4?tab=events"),
                    "https://df.test/organizations/4?tab=events",
                )


@override_settings(ALLOWED_HOSTS=["Status2.DF.test", ".df.test", "*", "backend"])
class CanonicalHostTests(SimpleTestCase):
    @override_settings(ORG_SITE_BASE_DOMAIN="df.test")
    def test_literal_hosts_the_base_and_www(self) -> None:
        self.assertEqual(
            canonical_hosts(),
            {"status2.df.test", "backend", "df.test", "www.df.test"},
        )

    @override_settings(ORG_SITE_BASE_DOMAIN="")
    def test_no_base_domain_adds_nothing(self) -> None:
        self.assertEqual(canonical_hosts(), {"status2.df.test", "backend"})
