from typing import Any

from django.http import HttpResponse
from django.test import Client, override_settings

from app.models import CustomUser
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import OrgUser
from orgsites.api_schemas import SiteContext
from orgsites.services import set_label
from orgsites.tests.base import OrgSiteTestCase


class SiteViewTests(OrgSiteTestCase):
    def body(self, response: HttpResponse) -> dict[str, Any]:
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        SiteContext.model_validate(response.json())
        return response.json()

    def expected(self, **changes: Any) -> dict[str, Any]:
        return {
            "kind": "canonical",
            "label": None,
            "organization": None,
            "canonical_url": "https://df.test:11443/",
            "replacement_url": None,
            "viewer": {"can_view_members": False},
            **changes,
        }

    def test_canonical(self) -> None:
        for host in ("df.test", "www.df.test", "testserver"):
            with self.subTest(host=host):
                response = Client(headers={"host": host}).get("/api/site/")
                self.assertEqual(self.body(response), self.expected())

    @override_settings(ORG_SITE_BASE_DOMAIN="")
    def test_empty_base_is_canonical(self) -> None:
        with self.assertNumQueries(0):
            response = self.on_site("riverside").get("/api/site/")
        self.assertEqual(self.body(response), self.expected())

    def test_org(self) -> None:
        self.org_a.logo = "https://cdn.example/riverside.png"
        self.org_a.description = "Dota by the river"
        self.org_a.members_private = True
        self.org_a.save()
        self.assertEqual(
            self.body(self.on_site("riverside").get("/api/site/")),
            self.expected(
                kind="org",
                label="riverside",
                organization={
                    "pk": self.org_a.pk,
                    "name": "Riverside Dota",
                    "logo": "https://cdn.example/riverside.png",
                    "description": "Dota by the river",
                    "members_private": True,
                },
                canonical_url=f"https://df.test:11443/organizations/{self.org_a.pk}",
            ),
        )

    def test_dead(self) -> None:
        self.assertEqual(
            self.body(self.on_site("nobody").get("/api/site/")),
            self.expected(kind="dead", label="nobody"),
        )
        set_org_feature(self.org_a, FeatureKey.SUBDOMAIN, enabled=False, actor=None)
        self.assertEqual(
            self.body(self.on_site("riverside").get("/api/site/")),
            self.expected(
                kind="dead",
                label="riverside",
                canonical_url=f"https://df.test:11443/organizations/{self.org_a.pk}",
            ),
        )

    def test_renamed(self) -> None:
        set_label(self.org_a, "river-dota", actor=None)
        self.assertEqual(
            self.body(self.on_site("riverside").get("/api/site/")),
            self.expected(
                kind="dead",
                label="riverside",
                canonical_url=f"https://df.test:11443/organizations/{self.org_a.pk}",
                replacement_url="https://river-dota.df.test:11443/",
            ),
        )

    def test_the_internal_host_answers_for_the_named_site(self) -> None:
        response = Client(
            headers={"host": "backend", "x-df-site-host": "riverside.df.test"}
        ).get("/api/site/")
        self.assertEqual(self.body(response)["kind"], "org")

    def test_viewer(self) -> None:
        member = CustomUser.objects.create_user(username="site_member")
        outsider = CustomUser.objects.create_user(username="site_outsider")
        OrgUser.objects.create(user=member, organization=self.org_a)
        OrgUser.objects.create(user=outsider, organization=self.org_b)

        def can_view(user: CustomUser | None) -> bool:
            client = self.on_site("riverside")
            if user is not None:
                client.force_login(user)
            viewer = self.body(client.get("/api/site/"))["viewer"]
            return viewer["can_view_members"]

        self.assertFalse(can_view(None))
        self.assertFalse(can_view(outsider))
        self.assertTrue(can_view(member))
        self.org_a.members_private = True
        self.org_a.save()
        self.assertFalse(can_view(member))
