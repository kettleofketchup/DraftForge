from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.tests.team_fixtures import TimedDraftFixture

LIST_PATHS = (
    "/api/drafts/",
    "/api/drafts.json",
    "/api/draftrounds/",
    "/api/draftrounds.json",
)


@override_settings(CACHEOPS_ENABLED=False)
class DraftListEndpointPermissionTests(TestCase):
    def setUp(self) -> None:
        self.fx = TimedDraftFixture(prefix="dlp")
        self.client = APIClient()
        self.site_staff = CustomUser.objects.create_user(
            username="dlp-site-staff", is_staff=True
        )
        self.member = CustomUser.objects.create_user(username="dlp-member")

    def test_lists_deny_anonymous(self) -> None:
        for path in LIST_PATHS:
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_lists_deny_non_staff(self) -> None:
        self.client.force_authenticate(self.member)
        for path in LIST_PATHS:
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_lists_allow_site_staff(self) -> None:
        self.client.force_authenticate(self.site_staff)
        for path in LIST_PATHS:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIsInstance(response.json(), list)
            self.assertTrue(response.json())

    def test_list_head_is_staff_only(self) -> None:
        self.client.force_authenticate(self.member)
        for path in ("/api/drafts/", "/api/draftrounds/"):
            self.assertEqual(self.client.head(path).status_code, 403, path)
        self.client.force_authenticate(self.site_staff)
        for path in ("/api/drafts/", "/api/draftrounds/"):
            self.assertEqual(self.client.head(path).status_code, 200, path)

    def test_retrieve_stays_public(self) -> None:
        draft_pk = self.fx.draft.pk
        round_pk = self.fx.round(1).pk
        for path in (
            f"/api/drafts/{draft_pk}/",
            f"/api/drafts/{draft_pk}.json",
            f"/api/draftrounds/{round_pk}/",
        ):
            self.assertEqual(self.client.get(path).status_code, 200, path)
