import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from unittest import mock

from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.test import Client, override_settings
from django.urls import include, path
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from common.site_scope import current_site_organization_id, site_organization_id
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from orgsites.middleware import OrgSiteMiddleware
from orgsites.services import release_label, set_label
from orgsites.tests.base import OrgSiteTestCase, site_host

NOT_HERE = {"detail": "Not found.", "code": "not_on_this_site"}


@api_view(["GET"])
@permission_classes([AllowAny])
def drf_probe(request: Request) -> Response:
    return Response(
        {
            "request": site_organization_id(request),
            "context": current_site_organization_id(),
        }
    )


async def async_probe(request: HttpRequest) -> HttpResponse:
    before = current_site_organization_id()
    if _barrier is not None:
        async with asyncio.timeout(10):
            await _barrier.wait()
    return JsonResponse({"before": before, "after": current_site_organization_id()})


def failing_probe(request: HttpRequest) -> HttpResponse:
    raise ValueError(f"site {current_site_organization_id()}")


_barrier: asyncio.Barrier | None = None

urlpatterns = [
    path("probe/drf/", drf_probe),
    path("probe/async/", async_probe),
    path("probe/fail/", failing_probe),
    path("", include("orgsites.urls")),
]


@contextmanager
def everything_served() -> Iterator[None]:
    with mock.patch.object(OrgSiteMiddleware, "process_view", lambda *args: None):
        yield


class DeadHostTests(OrgSiteTestCase):
    def assertUnavailable(
        self, response: HttpResponse, canonical: str, replacement: str | None
    ) -> None:
        self.assertEqual(response.status_code, 404)
        body = response.json()
        self.assertTrue(body.pop("detail"))
        self.assertEqual(
            body,
            {
                "code": "org_site_unavailable",
                "canonical_url": canonical,
                "replacement_url": replacement,
            },
        )

    def test_unknown_label(self) -> None:
        client = self.on_site("nobody")
        for url in ("/api/home-stats/", "/api/nope/", "/api/", "/discord/activity/"):
            with self.subTest(url=url):
                self.assertUnavailable(client.get(url), "https://df.test:11443/", None)
        response = client.get("/login/?next=/x")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "https://df.test:11443/")

    def test_two_labels_deep(self) -> None:
        self.assertUnavailable(
            self.on_site("a.riverside").get("/api/home-stats/"),
            "https://df.test:11443/",
            None,
        )

    def test_locked_or_released_label_leads_to_the_org_page(self) -> None:
        page = f"https://df.test:11443/organizations/{self.org_a.pk}"
        for retire in (
            lambda: set_org_feature(
                self.org_a, FeatureKey.SUBDOMAIN, enabled=False, actor=None
            ),
            lambda: release_label(self.org_a, actor=None),
        ):
            retire()
            client = self.on_site("riverside")
            self.assertUnavailable(client.get("/api/home-stats/"), page, None)
            for method in (client.get, client.head):
                response = method("/login/?next=/x")
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response["Location"], page)

    def test_replaced_label_keeps_path_and_query(self) -> None:
        set_label(self.org_a, "river-dota", actor=None)
        client = self.on_site("riverside")
        self.assertUnavailable(
            client.get("/api/home-stats/"),
            f"https://df.test:11443/organizations/{self.org_a.pk}",
            "https://river-dota.df.test:11443/",
        )
        response = client.get("/login/?next=/x&a=1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"], "https://river-dota.df.test:11443/login/?next=/x&a=1"
        )

    def test_other_methods_are_404(self) -> None:
        client = self.on_site("nobody")
        for url in ("/login/", "/api/home-stats/", "/api/site/"):
            for method in ("POST", "PUT", "DELETE", "OPTIONS"):
                with self.subTest(url=url, method=method):
                    self.assertUnavailable(
                        client.generic(method, url), "https://df.test:11443/", None
                    )

    def test_database_error_is_not_canonical(self) -> None:
        client = Client(
            headers={"host": site_host("riverside")}, raise_request_exception=False
        )
        with mock.patch(
            "orgsites.middleware.resolve_site", side_effect=DatabaseError("down")
        ):
            self.assertEqual(client.get("/api/home-stats/").status_code, 500)


class OrgHostTests(OrgSiteTestCase):
    def test_every_route_but_the_site_answer_is_refused(self) -> None:
        client = self.on_site("riverside")
        for url in (
            "/api/home-stats/",
            "/api/tournaments/",
            "/login/",
            "/admin/",
            "/api/internal/",
            "/api/nope/",
        ):
            with self.subTest(url=url):
                response = client.get(url)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), NOT_HERE)
        self.assertEqual(client.get("/api/site/").status_code, 200)

    async def test_the_async_path_refuses_too(self) -> None:
        client = self.on_site_async("riverside")
        for url in ("/api/home-stats/", "/api/nope/"):
            response = await client.get(url)
            self.assertEqual((response.status_code, response.json()), (404, NOT_HERE))
        response = await client.get("/api/site/")
        self.assertEqual(response.status_code, 200)
        dead = await self.on_site_async("nobody").get("/login/")
        self.assertEqual(dead["Location"], "https://df.test:11443/")

    def test_refusals_are_logged(self) -> None:
        with mock.patch("orgsites.middleware.log") as log:
            self.on_site("riverside").get("/api/home-stats/?token=secret")
        log.info.assert_called_once_with(
            "org_site_refused",
            system="org",
            subsystem="site",
            route="api/home-stats/",
            reason="not_on_this_site",
            method="GET",
            org_id=self.org_a.pk,
        )

    def test_canonical_hosts_are_served_as_before(self) -> None:
        for host in ("df.test", "www.df.test", "testserver", "backend"):
            with self.subTest(host=host):
                response = Client(headers={"host": host}).get("/api/home-stats/")
                self.assertEqual(response.status_code, 200)

    @override_settings(ORG_SITE_BASE_DOMAIN="")
    def test_an_empty_base_changes_nothing(self) -> None:
        response = self.on_site("riverside").get("/api/home-stats/")
        self.assertEqual(response.status_code, 200)

    @override_settings(ALLOWED_HOSTS=["testserver", "df.test"])
    def test_a_host_django_does_not_allow_is_400(self) -> None:
        response = self.on_site("riverside").get("/api/site/")
        self.assertEqual(response.status_code, 400)


@override_settings(ROOT_URLCONF=__name__)
class SiteHeaderTests(OrgSiteTestCase):
    def assertServed(self, served: bool, **headers: str) -> None:
        response = Client(headers=headers).get("/probe/drf/")
        self.assertIs(response.status_code == 200, served)

    def test_the_internal_host_is_narrowed(self) -> None:
        self.assertServed(False, host="backend", x_df_site_host="riverside.df.test")
        self.assertServed(
            False, host="backend:8000", x_df_site_host="Riverside.df.test:11443"
        )
        self.assertServed(False, host="backend", x_df_site_host="nobody.df.test")
        self.assertServed(False, host="backend", x_df_site_host="river_side.df.test")
        self.assertServed(True, host="backend", x_df_site_host="df.test")

    def test_public_hosts_ignore_the_header(self) -> None:
        self.assertServed(True, host="df.test", x_df_site_host="riverside.df.test")
        self.assertServed(False, host="riverside.df.test", x_df_site_host="df.test")

    def test_the_forwarded_host_is_never_read(self) -> None:
        self.assertServed(True, host="df.test", x_forwarded_host="riverside.df.test")
        self.assertServed(True, host="backend", x_forwarded_host="riverside.df.test")
        self.assertServed(False, host="riverside.df.test", x_forwarded_host="df.test")


@override_settings(ROOT_URLCONF=__name__)
class ScopeVariableTests(OrgSiteTestCase):
    def test_set_during_the_request_and_cleared_after(self) -> None:
        with everything_served():
            response = self.on_site("riverside").get("/probe/drf/")
        self.assertEqual(
            response.json(), {"request": self.org_a.pk, "context": self.org_a.pk}
        )
        self.assertIsNone(current_site_organization_id())

    def test_cleared_after_an_exception(self) -> None:
        with (
            everything_served(),
            self.assertRaisesMessage(ValueError, f"site {self.org_a.pk}"),
        ):
            self.on_site("riverside").get("/probe/fail/")
        self.assertIsNone(current_site_organization_id())

    def test_canonical_requests_have_no_site(self) -> None:
        response = self.on_canonical().get("/probe/drf/")
        self.assertEqual(response.json(), {"request": None, "context": None})

    def test_a_dead_site_never_counts_as_the_organization(self) -> None:
        release_label(self.org_a, actor=None)
        with mock.patch(
            "orgsites.views.site_context",
            side_effect=lambda request: {
                "request": site_organization_id(request),
                "context": current_site_organization_id(),
            },
        ):
            response = self.on_site("riverside").get("/api/site/")
        self.assertEqual(response.json(), {"request": None, "context": None})
