import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import Organization, OrgLog, OrgUser
from orgsites.api_schemas import SubdomainSettings
from orgsites.labels import HOLD
from orgsites.models import OrgSiteLabel
from orgsites.services import active_label, set_label


@override_settings(ORG_SITE_BASE_DOMAIN="df.test", SITE_URL="https://df.test:11443")
class SubdomainApiTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create_user(username="sub_owner")
        self.admin = CustomUser.objects.create_user(username="sub_admin")
        self.staff = CustomUser.objects.create_user(username="sub_staff")
        self.member = CustomUser.objects.create_user(username="sub_member")
        self.site_admin = CustomUser.objects.create_user(
            username="sub_site_admin", is_staff=True
        )
        self.org = Organization.objects.create(name="Riverside Dota", owner=self.owner)
        self.org.admins.add(self.admin)
        self.org.staff.add(self.staff)
        OrgUser.objects.create(user=self.member, organization=self.org)
        self.other = Organization.objects.create(name="Hillcrest League")
        self.unlock(True)
        self.url = f"/api/organizations/{self.org.pk}/subdomain/"

    def unlock(self, enabled: bool) -> None:
        set_org_feature(self.org, FeatureKey.SUBDOMAIN, enabled=enabled, actor=None)

    def call(
        self, method: str, user: CustomUser | None = None, body: Any = None
    ) -> Response:
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        return client.generic(
            method,
            self.url,
            "" if body is None else json.dumps(body),
            content_type="application/json",
        )

    def assertError(self, response: Response, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status, response.data)
        self.assertEqual(set(response.data), {"code", "detail"})
        self.assertEqual(response.data["code"], code)
        self.assertTrue(response.data["detail"])

    def test_route_name(self) -> None:
        self.assertEqual(reverse("org-subdomain", args=[self.org.pk]), self.url)

    def test_locked_feature_refuses_everyone(self) -> None:
        self.unlock(False)
        for user in (None, self.member, self.owner, self.site_admin):
            for method in ("GET", "PUT", "DELETE"):
                with self.subTest(user=user and user.username, method=method):
                    response = self.call(method, user, {"label": "riverside"})
                    self.assertError(response, 403, "feature_locked")
        self.assertFalse(OrgSiteLabel.objects.exists())

    def test_people_without_the_admin_role_are_refused(self) -> None:
        for user in (None, self.member, self.staff):
            for method in ("GET", "PUT", "DELETE"):
                with self.subTest(user=user and user.username, method=method):
                    response = self.call(method, user, {"label": "riverside"})
                    self.assertIn(
                        response.status_code, (401, 403) if user is None else (403,)
                    )
                    if user is not None:
                        self.assertEqual(response.data["code"], "not_permitted")
        self.assertFalse(OrgSiteLabel.objects.exists())

    def test_admins_owner_and_site_admins_manage_the_label(self) -> None:
        for user in (self.admin, self.owner, self.site_admin):
            with self.subTest(user=user.username):
                self.assertEqual(self.call("GET", user).status_code, 200)
                saved = self.call("PUT", user, {"label": "riverside"})
                self.assertEqual(saved.status_code, 200, saved.data)
                entry = OrgLog.objects.filter(action="set_subdomain").latest("pk")
                self.assertEqual(entry.actor, user)
                self.assertEqual(self.call("DELETE", user).status_code, 200)

    def test_missing_organization_is_404(self) -> None:
        self.url = "/api/organizations/999999/subdomain/"
        self.assertEqual(self.call("GET", self.site_admin).status_code, 404)

    def test_get_before_a_label_is_chosen(self) -> None:
        response = self.call("GET", self.owner)
        self.assertEqual(
            response.json(),
            {
                "enabled": True,
                "base_domain": "df.test",
                "label": None,
                "url": None,
                "held": [],
            },
        )

    def test_put_returns_the_live_address_and_held_names(self) -> None:
        self.call("PUT", self.owner, {"label": "river-dota"})
        response = self.call("PUT", self.owner, {"label": " Riverside "})
        self.assertEqual(response.status_code, 200, response.data)
        body = SubdomainSettings.model_validate(response.json())
        self.assertEqual(body.label, "riverside")
        self.assertEqual(body.url, "https://riverside.df.test:11443/")
        held = OrgSiteLabel.objects.get(label="river-dota")
        assert held.released_at is not None
        self.assertEqual(
            [(row.label, row.until) for row in body.held],
            [("river-dota", held.released_at + HOLD)],
        )
        self.assertIsNotNone(
            datetime.fromisoformat(response.json()["held"][0]["until"]).tzinfo
        )
        self.assertEqual(self.call("GET", self.owner).json(), response.json())

    def test_delete_holds_the_name_and_repeats_safely(self) -> None:
        self.call("PUT", self.owner, {"label": "riverside"})
        first = self.call("DELETE", self.owner)
        second = self.call("DELETE", self.owner)
        for response in (first, second):
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.json()["label"])
            self.assertIsNone(response.json()["url"])
            self.assertEqual(
                [row["label"] for row in response.json()["held"]], ["riverside"]
            )
        self.assertEqual(OrgLog.objects.filter(action="release_subdomain").count(), 1)

    def test_label_errors(self) -> None:
        set_label(self.other, "hillcrest", actor=None)
        for raw, code in (
            ("", "invalid_label"),
            ("https://riverside.df.test/", "invalid_label"),
            ("admin", "reserved_label"),
            ("hillcrest", "label_taken"),
        ):
            with self.subTest(raw=raw):
                response = self.call("PUT", self.owner, {"label": raw})
                self.assertError(response, 400, code)
        self.assertIsNone(active_label(self.org.pk))

    def test_too_many_names(self) -> None:
        for days, label in enumerate(("river-one", "river-two", "river-three"), 1):
            OrgSiteLabel.objects.create(
                label=label,
                organization=self.org,
                released_at=timezone.now() - timedelta(days=days),
            )
        self.call("PUT", self.owner, {"label": "riverside"})
        response = self.call("PUT", self.owner, {"label": "river-four"})
        self.assertError(response, 400, "too_many_held")
        self.assertEqual(active_label(self.org.pk), "riverside")

    @override_settings(ALLOWED_HOSTS=["testserver", "status2.df.test"])
    def test_a_literal_host_of_this_server_is_reserved(self) -> None:
        response = self.call("PUT", self.owner, {"label": "status2"})
        self.assertError(response, 400, "reserved_label")

    @override_settings(ALLOWED_HOSTS=["testserver", "status2.df.test"])
    def test_a_host_added_later_does_not_block_the_live_label(self) -> None:
        OrgSiteLabel.objects.create(label="status2", organization=self.org)
        response = self.call("PUT", self.owner, {"label": "status2"})
        self.assertEqual(response.status_code, 200, response.data)

    def test_malformed_bodies(self) -> None:
        for body in (
            {},
            [],
            {"label": None},
            {"label": 12},
            {"label": "riverside", "x": 1},
        ):
            with self.subTest(body=body):
                response = self.call("PUT", self.owner, body)
                self.assertError(response, 400, "invalid_request")
        self.assertIsNone(active_label(self.org.pk))

    def test_only_json_is_read(self) -> None:
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.put(
            self.url,
            "label=riverside",
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(response.status_code, 415)
        self.assertIsNone(active_label(self.org.pk))

    @override_settings(ORG_SITE_BASE_DOMAIN="")
    def test_without_a_base_domain_the_label_is_read_only(self) -> None:
        OrgSiteLabel.objects.create(label="riverside", organization=self.org)
        self.assertEqual(
            self.call("GET", self.owner).json(),
            {
                "enabled": False,
                "base_domain": "",
                "label": "riverside",
                "url": None,
                "held": [],
            },
        )
        for method in ("PUT", "DELETE"):
            with self.subTest(method=method):
                response = self.call(method, self.owner, {"label": "river-dota"})
                self.assertError(response, 409, "org_sites_disabled")
        self.assertEqual(active_label(self.org.pk), "riverside")
        self.assertEqual(self.call("PUT", self.member).status_code, 403)


class ExporterTests(SimpleTestCase):
    def test_script_runs_isolated_without_django(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
        script = Path(settings.BASE_DIR) / "orgsites" / "export_schema.py"
        result = subprocess.run(
            [sys.executable, "-I", str(script)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        definitions = json.loads(result.stdout)["schema"]["$defs"]
        self.assertEqual(
            set(definitions["SubdomainSettings"]["required"]),
            {"enabled", "base_domain", "label", "url", "held"},
        )
        self.assertIn("HeldLabel", definitions)
