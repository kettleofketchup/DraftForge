from collections.abc import Iterator
from unittest import mock

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.test import Client, override_settings
from django.urls import path

from org.feature_keys import FeatureKey
from org.features import set_org_feature
from orgsites.services import set_label
from orgsites.tests.base import OrgSiteTestCase
from orgsites.tests.test_middleware import everything_served

CSRF_TOKEN = "a" * 32


def write_probe(request: HttpRequest) -> HttpResponse:
    return HttpResponse("written")


urlpatterns = [path("probe/write/", write_probe)]


@override_settings(
    ROOT_URLCONF=__name__,
    CSRF_TRUSTED_ORIGINS=["https://tools.df.test", "https://*.df.test"],
)
class OriginRuleTests(OrgSiteTestCase):
    def setUp(self) -> None:
        super().setUp()
        set_org_feature(self.org_b, FeatureKey.SUBDOMAIN, enabled=True, actor=None)
        set_label(self.org_b, "hillcrest", actor=None)
        set_label(self.org_b, "hillcrest-two", actor=None)

    def post(self, host: str, **headers: str) -> HttpResponse:
        client = Client(enforce_csrf_checks=True)
        client.cookies[settings.CSRF_COOKIE_NAME] = CSRF_TOKEN
        return client.post(
            "/probe/write/",
            secure=True,
            headers={"host": host, "x-csrftoken": CSRF_TOKEN, **headers},
        )

    def sources(self, origin: str) -> Iterator[dict[str, str]]:
        for headers in ({"origin": origin}, {"referer": f"{origin}/some/page?x=1"}):
            with self.subTest(**headers):
                yield headers

    def assertCrossSite(self, response: HttpResponse) -> None:
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(response.json()["code"], "cross_site_request")

    def test_django_alone_accepts_every_sibling(self) -> None:
        with mock.patch("orgsites.middleware.is_cross_site", return_value=False):
            for headers in self.sources("https://nobody.df.test"):
                self.assertEqual(self.post("df.test", **headers).content, b"written")

    def test_canonical_host_refuses_names_under_the_base(self) -> None:
        for name in (
            "riverside",
            "nobody",
            "hillcrest",
            "a.riverside",
            "RIVERSIDE",
        ):
            for headers in self.sources(f"https://{name}.df.test"):
                self.assertCrossSite(self.post("df.test", **headers))

    def test_canonical_host_accepts_canonical_and_listed_origins(self) -> None:
        for name in ("df.test", "www.df.test", "tools.df.test"):
            for headers in self.sources(f"https://{name}"):
                self.assertEqual(self.post("df.test", **headers).content, b"written")

    def test_a_listed_origin_is_matched_exactly(self) -> None:
        for origin in ("https://tools.df.test:8443", "http://tools.df.test"):
            for headers in self.sources(origin):
                self.assertCrossSite(self.post("df.test", **headers))

    def test_origin_wins_over_referer(self) -> None:
        self.assertCrossSite(
            self.post(
                "df.test",
                origin="https://nobody.df.test",
                referer="https://df.test/",
            )
        )

    def test_foreign_and_null_origins_are_left_to_django(self) -> None:
        for origin in ("null", "https://other.example", "https://[bad"):
            with self.subTest(origin=origin):
                response = self.post("df.test", origin=origin)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(b"cross_site_request", response.content)

    def test_org_host_refuses_every_other_host(self) -> None:
        for origin in (
            "https://hillcrest-two.df.test",
            "https://nobody.df.test",
            "https://df.test",
            "https://www.df.test",
            "https://tools.df.test",
            "https://other.example",
        ):
            for headers in self.sources(origin):
                self.assertCrossSite(self.post("riverside.df.test", **headers))
        for origin in ("null", "", "https://[bad"):
            with self.subTest(origin=origin):
                self.assertCrossSite(self.post("riverside.df.test", origin=origin))

    def test_org_host_accepts_itself(self) -> None:
        with everything_served():
            for headers in self.sources("https://riverside.df.test"):
                self.assertEqual(
                    self.post("riverside.df.test", **headers).content, b"written"
                )

    def test_without_either_header_django_decides(self) -> None:
        for host in ("df.test", "riverside.df.test"):
            with self.subTest(host=host):
                response = self.post(host)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(b"cross_site_request", response.content)

    def test_reads_are_not_checked(self) -> None:
        response = Client(headers={"host": "df.test"}).get(
            "/probe/write/", headers={"origin": "https://nobody.df.test"}
        )
        self.assertEqual(response.status_code, 200)

    @override_settings(ORG_SITE_BASE_DOMAIN="")
    def test_an_empty_base_leaves_it_to_django(self) -> None:
        for headers in self.sources("https://nobody.df.test"):
            self.assertEqual(self.post("df.test", **headers).content, b"written")
