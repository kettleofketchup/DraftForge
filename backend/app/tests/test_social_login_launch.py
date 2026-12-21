"""Discord login: a frontend GET is bridged to the POST-only social:begin."""

import re
from urllib.parse import parse_qs, urlparse

from django.test import Client, TestCase, override_settings

NAVIGATE_HEADERS = {
    "HTTP_SEC_FETCH_SITE": "same-origin",
    "HTTP_SEC_FETCH_MODE": "navigate",
    "HTTP_SEC_FETCH_DEST": "document",
}


@override_settings(SOCIAL_AUTH_DISCORD_KEY="123456789012345678")
class DiscordLoginLaunchTest(TestCase):
    def test_begin_rejects_get(self) -> None:
        resp = self.client.get("/login/discord/")
        self.assertEqual(resp.status_code, 405)

    def test_launch_renders_csrf_form_posting_to_begin(self) -> None:
        resp = self.client.get(
            "/login/discord/launch/",
            {"next": "/leagues/3?tab=info"},
            **NAVIGATE_HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "social_django/launch.html")
        body = resp.content.decode()
        self.assertIn('action="/login/discord/"', body)
        self.assertIn('name="csrfmiddlewaretoken"', body)
        self.assertIn('name="next" value="/leagues/3?tab=info"', body)
        self.assertEqual(resp["X-Frame-Options"], "DENY")

    def test_launch_rejects_cross_site_navigation(self) -> None:
        resp = self.client.get(
            "/login/discord/launch/",
            HTTP_SEC_FETCH_SITE="cross-site",
            HTTP_SEC_FETCH_MODE="navigate",
            HTTP_SEC_FETCH_DEST="document",
            HTTP_REFERER="https://evil.example/",
        )
        self.assertEqual(resp.status_code, 400)

    def test_begin_post_requires_csrf(self) -> None:
        client = Client(enforce_csrf_checks=True)
        resp = client.post("/login/discord/")
        self.assertEqual(resp.status_code, 403)

    def test_launch_form_post_redirects_to_discord(self) -> None:
        client = Client(enforce_csrf_checks=True)
        launch = client.get("/login/discord/launch/", **NAVIGATE_HEADERS)
        match = re.search(
            r'name="csrfmiddlewaretoken" value="([^"]+)"', launch.content.decode()
        )
        assert match is not None
        resp = client.post("/login/discord/", {"csrfmiddlewaretoken": match.group(1)})
        self.assertEqual(resp.status_code, 302)
        url = urlparse(resp["Location"])
        self.assertEqual(url.netloc, "discord.com")
        self.assertEqual(url.path, "/api/oauth2/authorize")
        self.assertIn("state", parse_qs(url.query))
