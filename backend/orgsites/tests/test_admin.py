from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from app.models import CustomUser
from org.models import Organization, OrgLog
from orgsites.models import OrgSiteLabel


class OrgSiteLabelAdminTests(TestCase):
    def setUp(self) -> None:
        self.superuser = CustomUser.objects.create_superuser(
            username="label_admin", password="testpass"
        )
        self.org = Organization.objects.create(name="Riverside Dota")
        self.client.force_login(self.superuser)
        self.list_url = reverse("admin:orgsites_orgsitelabel_changelist")
        self.add_url = reverse("admin:orgsites_orgsitelabel_add")

    def add(self, label: str, date: str = "2026-01-02") -> int:
        response = self.client.post(
            self.add_url,
            {"label": label, "released_at_0": date, "released_at_1": "10:00:00"},
        )
        return response.status_code

    def delete_logs(self) -> list[dict[str, str]]:
        return list(
            OrgLog.objects.filter(action="release_subdomain")
            .order_by("pk")
            .values_list("details", flat=True)
        )

    def test_a_name_can_be_blocked_with_a_held_row(self) -> None:
        self.assertEqual(self.client.get(self.add_url).status_code, 200)
        self.assertEqual(self.add(" Lobby-Bot "), 302)
        row = OrgSiteLabel.objects.get()
        self.assertEqual(row.label, "lobby-bot")
        self.assertIsNone(row.organization_id)
        self.assertIsNotNone(row.released_at)

    def test_a_blocked_name_must_be_a_valid_label(self) -> None:
        for label in ("bad_name", "https://riverside.df.events/"):
            with self.subTest(label=label):
                self.assertEqual(self.add(label), 200)
        self.assertFalse(OrgSiteLabel.objects.exists())

    def test_a_blocked_name_needs_a_release_date(self) -> None:
        self.assertEqual(self.add("lobby-bot", date=""), 200)
        self.assertFalse(OrgSiteLabel.objects.exists())

    def test_a_used_name_cannot_be_blocked_again(self) -> None:
        OrgSiteLabel.objects.create(label="riverside", organization=self.org)
        self.assertEqual(self.add("Riverside"), 200)
        self.assertEqual(OrgSiteLabel.objects.count(), 1)

    def test_existing_rows_are_read_only(self) -> None:
        row = OrgSiteLabel.objects.create(label="riverside", organization=self.org)
        url = reverse("admin:orgsites_orgsitelabel_change", args=[row.pk])
        self.assertContains(self.client.get(url), "riverside")
        self.assertEqual(self.client.post(url, {"label": "other"}).status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.label, "riverside")

    def test_rows_of_missing_orgs_are_listed(self) -> None:
        OrgSiteLabel.objects.create(label="blocked", released_at=timezone.now())
        OrgSiteLabel.objects.create(label="orphan", organization_id=999_999)
        response = self.client.get(self.list_url)
        self.assertContains(response, "blocked")
        self.assertContains(response, "orphan")

    def test_deleting_a_held_row_is_logged_for_its_org(self) -> None:
        row = OrgSiteLabel.objects.create(
            label="riverside",
            organization=self.org,
            released_at=timezone.now() - timedelta(days=1),
        )
        response = self.client.post(
            reverse("admin:orgsites_orgsitelabel_delete", args=[row.pk]),
            {"post": "yes"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(OrgSiteLabel.objects.exists())
        entry = OrgLog.objects.get(action="release_subdomain")
        self.assertEqual(entry.details, {"old": "riverside", "by": "site_admin"})
        self.assertEqual(entry.organization, self.org)
        self.assertEqual(entry.actor, self.superuser)

    def test_bulk_delete_logs_each_row_that_has_an_org(self) -> None:
        now = timezone.now()
        rows = [
            OrgSiteLabel.objects.create(
                label="river-one", organization=self.org, released_at=now
            ),
            OrgSiteLabel.objects.create(
                label="river-two", organization=self.org, released_at=now
            ),
            OrgSiteLabel.objects.create(label="blocked", released_at=now),
            OrgSiteLabel.objects.create(
                label="orphan", organization_id=999_999, released_at=now
            ),
        ]
        response = self.client.post(
            self.list_url,
            {
                "action": "delete_selected",
                "_selected_action": [row.pk for row in rows],
                "post": "yes",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(OrgSiteLabel.objects.exists())
        self.assertCountEqual(
            self.delete_logs(),
            [
                {"old": "river-one", "by": "site_admin"},
                {"old": "river-two", "by": "site_admin"},
            ],
        )
