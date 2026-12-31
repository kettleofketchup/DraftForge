from cacheops import cached_as
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.test import override_settings
from django.urls import path

from common.site_scope import current_site_organization_id
from org.models import Organization
from orgsites.tests.base import OrgSiteCacheTestCase, OrgSiteMixin, OrgSiteTestCase
from orgsites.tests.test_middleware import everything_served


@cached_as(Organization, extra="orgsites-wrong-sample", timeout=60)
def wrongly_cached_names() -> list[str]:
    rows = Organization.objects.nocache().order_by("pk")
    site = current_site_organization_id()
    if site is not None:
        rows = rows.filter(pk=site)
    return [org.name for org in rows]


def wrong_view(request: HttpRequest) -> HttpResponse:
    return JsonResponse({"names": wrongly_cached_names()})


urlpatterns = [path("wrong/", wrong_view)]


class WarmThenRead(OrgSiteMixin):
    def names_after_a_canonical_read(self) -> list[str]:
        with everything_served():
            self.on_canonical().get("/wrong/")
            return self.on_site("riverside").get("/wrong/").json()["names"]


@override_settings(ROOT_URLCONF=__name__)
class CacheTestCaseTests(WarmThenRead, OrgSiteCacheTestCase):
    def test_the_second_identical_read_is_a_hit(self) -> None:
        with self.cached_calls() as calls:
            for _ in range(2):
                self.on_canonical().get("/wrong/")
        wanted = wrongly_cached_names.__wrapped__
        self.assertEqual([hit for func, hit in calls if func is wanted], [False, True])

    def test_a_wrongly_cached_view_is_caught(self) -> None:
        self.assertIn("Hillcrest League", self.names_after_a_canonical_read())


@override_settings(ROOT_URLCONF=__name__)
class PlainTestCaseTests(WarmThenRead, OrgSiteTestCase):
    def test_the_same_check_would_miss_it(self) -> None:
        self.assertEqual(self.names_after_a_canonical_read(), ["Riverside Dota"])
