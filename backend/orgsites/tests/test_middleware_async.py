import asyncio
from unittest import mock

from django.test import override_settings

from common.site_scope import current_site_organization_id
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from orgsites.services import set_label
from orgsites.tests import test_middleware as probes
from orgsites.tests.base import OrgSiteTestCase


@override_settings(ROOT_URLCONF=probes.__name__)
class AsyncScopeTests(OrgSiteTestCase):
    def setUp(self) -> None:
        super().setUp()
        set_org_feature(self.org_b, FeatureKey.SUBDOMAIN, enabled=True, actor=None)
        set_label(self.org_b, "hillcrest", actor=None)

    async def fetch(self, label: str, url: str) -> dict[str, int | None]:
        response = await self.on_site_async(label).get(url)
        self.assertEqual(response.status_code, 200)
        return response.json()

    async def test_sync_and_async_views_read_their_site(self) -> None:
        with probes.everything_served():
            sync_view = await self.fetch("riverside", "/probe/drf/")
            async_view = await self.fetch("riverside", "/probe/async/")
        self.assertEqual(
            sync_view, {"request": self.org_a.pk, "context": self.org_a.pk}
        )
        self.assertEqual(async_view, {"before": self.org_a.pk, "after": self.org_a.pk})
        self.assertIsNone(current_site_organization_id())

    async def test_overlapping_requests_keep_their_own_site(self) -> None:
        with (
            probes.everything_served(),
            mock.patch.object(probes, "_barrier", asyncio.Barrier(2)),
        ):
            answers = await asyncio.gather(
                self.fetch("riverside", "/probe/async/"),
                self.fetch("hillcrest", "/probe/async/"),
            )
        self.assertEqual(
            answers,
            [{"before": org.pk, "after": org.pk} for org in (self.org_a, self.org_b)],
        )

    async def test_cleared_after_an_exception(self) -> None:
        with (
            probes.everything_served(),
            self.assertRaisesMessage(ValueError, f"site {self.org_a.pk}"),
        ):
            await self.on_site_async("riverside").get("/probe/fail/")
        self.assertIsNone(current_site_organization_id())
