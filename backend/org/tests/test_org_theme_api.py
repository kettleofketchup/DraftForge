from typing import Any

from django.test import TestCase
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from org.models import Organization, OrgLog, OrgTheme, OrgUser
from org.theme.schemas import OrgThemeResponse

THEME: dict[str, Any] = {
    "base": "aegis",
    "primary": "#c2410c",
    "accent": None,
    "background_tint": None,
    "radius": "small",
    "heading_font": None,
}


class OrgThemeApiTests(TestCase):
    def setUp(self) -> None:
        self.site_admin = self._user("site_admin", is_staff=True)
        self.owner = self._user("owner")
        self.admin = self._user("admin")
        self.staff = self._user("staff")
        self.promoter = self._user("promoter")
        self.member = self._user("member")
        self.other_admin = self._user("other_admin")
        self.org = Organization.objects.create(name="Theme Api Org", owner=self.owner)
        self.org.admins.add(self.admin)
        self.org.staff.add(self.staff)
        self.org.promoters.add(self.promoter)
        for user in (self.promoter, self.member):
            OrgUser.objects.create(user=user, organization=self.org)
        self.other_org = Organization.objects.create(name="Other Theme Api Org")
        self.other_org.admins.add(self.other_admin)
        self.client = APIClient()
        self.url = f"/api/organizations/{self.org.pk}/theme/"

    def _user(self, name: str, **fields: Any) -> CustomUser:
        return CustomUser.objects.create_user(username=f"orgtheme_{name}", **fields)

    def _as(self, user: CustomUser | None) -> APIClient:
        self.client.force_authenticate(user=user)
        return self.client

    def _put(self, body: Any, user: CustomUser | None = None) -> Response:
        return self._as(user or self.admin).put(self.url, body, format="json")

    def _rows(self) -> int:
        return OrgTheme.objects.nocache().count()

    def test_url_name(self) -> None:
        self.assertEqual(reverse("org-theme", args=[self.org.pk]), self.url)

    def test_anonymous_get_without_a_theme(self) -> None:
        response = self._as(None).get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"organization_pk": self.org.pk, "theme": None}
        )
        self.assertEqual(self._rows(), 0)

    def test_anonymous_get_returns_only_the_theme(self) -> None:
        self.assertEqual(self._put(THEME).status_code, 200)
        response = self._as(None).get(self.url)
        self.assertEqual(
            response.json(), {"organization_pk": self.org.pk, "theme": THEME}
        )
        OrgThemeResponse.model_validate(response.json())

    def test_unknown_org_404(self) -> None:
        url = "/api/organizations/999999/theme/"
        client = self._as(self.site_admin)
        for response in (
            client.get(url),
            client.put(url, THEME, format="json"),
            client.delete(url),
        ):
            self.assertEqual(response.status_code, 404)

    def test_admin_roles_can_write(self) -> None:
        for user in (self.owner, self.admin, self.site_admin):
            with self.subTest(user=user.username):
                response = self._put(THEME, user)
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(
                    response.json(), {"organization_pk": self.org.pk, "theme": THEME}
                )
                response = self._as(user).delete(self.url)
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(
                    response.json(), {"organization_pk": self.org.pk, "theme": None}
                )
                self.assertEqual(self._rows(), 0)
        self.assertEqual(
            list(
                OrgLog.objects.filter(organization=self.org)
                .order_by("pk")
                .values_list("actor", flat=True)
            ),
            [
                user.pk
                for user in (self.owner, self.admin, self.site_admin)
                for _ in range(2)
            ],
        )

    def test_other_roles_are_refused(self) -> None:
        self._put(THEME)
        for user in (self.staff, self.promoter, self.member, self.other_admin):
            for method in ("put", "delete"):
                with self.subTest(user=user.username, method=method):
                    send = getattr(self._as(user), method)
                    response = send(self.url, {"base": "slate"}, format="json")
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.data["code"], "not_permitted")
        for method in ("put", "delete"):
            with self.subTest(user="anonymous", method=method):
                send = getattr(self._as(None), method)
                response = send(self.url, {"base": "slate"}, format="json")
                self.assertIn(response.status_code, (401, 403))
        self.assertEqual(self._as(None).get(self.url).json()["theme"], THEME)

    def test_permission_is_checked_before_the_body(self) -> None:
        malformed = {"data": "{not json", "content_type": "application/json"}
        for user, status in ((self.member, 403), (self.admin, 400)):
            with self.subTest(user=user.username):
                response = self._as(user).put(self.url, **malformed)
                self.assertEqual(response.status_code, status)

    def test_invalid_colour_body(self) -> None:
        response = self._put({"base": "slate", "primary": "url(evil)"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(),
            {
                "error": "Some theme settings are not valid.",
                "code": "invalid_theme",
                "errors": {"primary": "Use a colour like #1a2b3c."},
            },
        )
        self.assertEqual(self._rows(), 0)

    def test_every_field_has_a_message_and_no_input_is_echoed(self) -> None:
        response = self._put({field: "evil" for field in [*THEME, "evil_key"]})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["errors"],
            {
                "base": "Choose a theme from the list.",
                "primary": "Use a colour like #1a2b3c.",
                "accent": "Use a colour like #1a2b3c.",
                "background_tint": "Use a colour like #1a2b3c.",
                "radius": "Choose a corner style from the list.",
                "heading_font": "Choose a heading font from the list.",
                "non_field_errors": "Unknown theme setting.",
            },
        )
        self.assertNotIn(b"evil", response.content)

    def test_missing_base_and_non_object_bodies(self) -> None:
        self.assertEqual(
            self._put({}).json()["errors"], {"base": "Choose a theme from the list."}
        )
        for body in ([], "slate"):
            with self.subTest(body=body):
                response = self._put(body)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json()["errors"],
                    {"non_field_errors": "Send the theme settings as an object."},
                )

    def test_put_replaces_and_null_clears_one_override(self) -> None:
        self._put(THEME)
        response = self._put({**THEME, "primary": None})
        self.assertEqual(response.json()["theme"], {**THEME, "primary": None})
        response = self._put({"base": "aegis"})
        self.assertIsNone(response.json()["theme"]["radius"])

    def test_delete_without_a_theme(self) -> None:
        response = self._as(self.admin).delete(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["theme"])
