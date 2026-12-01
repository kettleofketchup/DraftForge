from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from org.discord_sync.schemas import MembershipSyncStatus
from org.models import Organization, OrgDiscordMembershipSync, OrgUser

GUILD = "900000000000000070"


class MembershipSyncApiTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="api_owner")
        self.admin = CustomUser.objects.create(username="api_admin")
        self.staff = CustomUser.objects.create(username="api_staff")
        self.promoter = CustomUser.objects.create(username="api_promoter")
        self.member = CustomUser.objects.create(username="api_member")
        self.org = Organization.objects.create(
            name="Api sync", owner=self.owner, discord_server_id=GUILD
        )
        self.org.admins.add(self.admin)
        self.org.staff.add(self.staff)
        self.org.promoters.add(self.promoter)
        for user in (self.owner, self.admin, self.staff, self.promoter, self.member):
            OrgUser.objects.create(organization=self.org, user=user)
        self.url = f"/api/organizations/{self.org.pk}/discord-membership-sync/"

    def client_for(self, user: CustomUser | None) -> APIClient:
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        return client

    def test_get_shape_validates_with_pydantic(self) -> None:
        response = self.client_for(self.admin).get(self.url)
        self.assertEqual(response.status_code, 200)
        body = MembershipSyncStatus.model_validate(response.json())
        self.assertEqual(
            (body.enabled, body.state, body.generation, body.guild_id),
            (False, "disabled", 0, GUILD),
        )
        self.assertEqual(
            response.json()["summary"],
            {
                "added": 0,
                "reactivated": 0,
                "deactivated": 0,
                "protected": 0,
                "unlinked_unchanged": 0,
                "failed": 0,
            },
        )

    def test_manual_deadline_is_independent_of_automatic_schedule(self) -> None:
        client = self.client_for(self.admin)
        client.patch(
            self.url, {"enabled": True, "expected_generation": 0}, format="json"
        )
        now = timezone.now()
        automatic_at = now + timedelta(minutes=15)
        OrgDiscordMembershipSync.objects.filter(organization=self.org).update(
            next_reconcile_at=automatic_at
        )
        body = client.get(self.url).json()
        self.assertIsNone(body["manual_reconcile_available_at"])
        self.assertEqual(
            MembershipSyncStatus.model_validate(body).next_reconcile_at, automatic_at
        )
        with patch("org.discord_sync.config.timezone.now", return_value=now):
            response = client.post(
                self.url + "reconcile/", {"expected_generation": 1}, format="json"
            )
        self.assertEqual(response.status_code, 202)
        deadline = now + timedelta(seconds=60)
        status = MembershipSyncStatus.model_validate(response.json())
        self.assertEqual(status.manual_reconcile_available_at, deadline)
        with patch("org.discord_sync.config.timezone.now", return_value=deadline):
            response = client.post(
                self.url + "reconcile/", {"expected_generation": 1}, format="json"
            )
        self.assertEqual(response.status_code, 202)

    def test_permissions_matrix(self) -> None:
        for user, expected in [
            (self.owner, 200),
            (self.admin, 200),
            (self.staff, 403),
            (self.promoter, 403),
            (self.member, 403),
            (None, 401),
        ]:
            with self.subTest(user=user):
                client = self.client_for(user)
                self.assertIn(
                    client.get(self.url).status_code,
                    {expected, 403} if user is None else {expected},
                )
                generation = OrgDiscordMembershipSync.for_org(self.org).generation
                response = client.patch(
                    self.url,
                    {"enabled": True, "expected_generation": generation},
                    format="json",
                )
                self.assertIn(
                    response.status_code, {200} if expected == 200 else {401, 403}
                )
                if expected == 200:
                    client.patch(
                        self.url,
                        {
                            "enabled": False,
                            "expected_generation": response.json()["generation"],
                        },
                        format="json",
                    )
        self.assertFalse(
            OrgDiscordMembershipSync.objects.get(organization=self.org).enabled
        )

    def test_patch_enables_and_conflicts(self) -> None:
        client = self.client_for(self.admin)
        response = client.patch(
            self.url, {"enabled": True, "expected_generation": 0}, format="json"
        )
        self.assertEqual(
            (
                response.status_code,
                response.json()["state"],
                response.json()["generation"],
            ),
            (200, "pending", 1),
        )
        conflict = client.patch(
            self.url, {"enabled": True, "expected_generation": 0}, format="json"
        )
        self.assertEqual(
            (conflict.status_code, conflict.json()["code"]),
            (409, "configuration_changed"),
        )
        extra = client.patch(
            self.url,
            {"enabled": False, "expected_generation": 1, "generation": 5},
            format="json",
        )
        self.assertEqual(extra.status_code, 400)

    def test_patch_guild_required(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=None)
        client = self.client_for(self.admin)
        generation = client.get(self.url).json()["generation"]
        response = client.patch(
            self.url,
            {"enabled": True, "expected_generation": generation},
            format="json",
        )
        self.assertEqual(
            (response.status_code, response.json()["code"]), (400, "guild_required")
        )

    def test_patch_csrf_required(self) -> None:
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.admin)
        response = client.patch(
            self.url, {"enabled": True, "expected_generation": 0}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("CSRF", response.json()["detail"])

    def test_reconcile_cooldown_429(self) -> None:
        client = self.client_for(self.admin)
        client.patch(
            self.url, {"enabled": True, "expected_generation": 0}, format="json"
        )
        first = client.post(
            self.url + "reconcile/", {"expected_generation": 1}, format="json"
        )
        self.assertEqual(first.status_code, 202)
        second = client.post(
            self.url + "reconcile/", {"expected_generation": 1}, format="json"
        )
        self.assertEqual((second.status_code, second.json()["code"]), (429, "cooldown"))

    def test_reconcile_returns_202_no_network(self) -> None:
        client = self.client_for(self.owner)
        client.patch(
            self.url, {"enabled": True, "expected_generation": 0}, format="json"
        )
        with (
            patch("requests.Session.request", side_effect=AssertionError("network")),
            patch("requests.get", side_effect=AssertionError("network")),
        ):
            response = client.post(
                self.url + "reconcile/", {"expected_generation": 1}, format="json"
            )
        self.assertEqual(response.status_code, 202)
        MembershipSyncStatus.model_validate(response.json())

    def test_reconcile_requires_enabled(self) -> None:
        response = self.client_for(self.admin).post(
            self.url + "reconcile/", {"expected_generation": 0}, format="json"
        )
        self.assertEqual(
            (response.status_code, response.json()["code"]),
            (409, "configuration_changed"),
        )
