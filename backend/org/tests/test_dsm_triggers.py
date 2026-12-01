from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.models import DiscordServerManagement
from discordbot.server_management.constants import pending_key
from discordbot.server_management.hooks import enqueue_management_sync
from org.models import Organization
from user.discord_accounts import merge_discord_accounts

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_dsm_triggers",
    }
}
APPLY = "discordbot.server_management.tasks.sync_org_discord_management.apply_async"
GUILD = "100000000000000061"


@override_settings(CACHES=LOCMEM)
class ManagementSyncTriggerTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.owner = CustomUser.objects.create_user(username="trg_owner", password="x")
        self.admin = CustomUser.objects.create_user(username="trg_admin", password="x")
        self.member = CustomUser.objects.create_user(
            username="trg_member", password="x", discordId="500000000000000061"
        )
        self.org = Organization.objects.create(
            name="Trigger Org", discord_server_id=GUILD, owner=self.owner
        )
        self.org.admins.add(self.admin)
        self.management = DiscordServerManagement.objects.create(
            organization=self.org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=GUILD,
            verified_at=timezone.now(),
        )
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def _row(self) -> DiscordServerManagement:
        return DiscordServerManagement.objects.get(pk=self.management.pk)

    def _clear_pending(self) -> None:
        cache.delete(pending_key(self.org.pk))

    def _assert_enqueued(self, apply_async: mock.MagicMock, times: int = 1) -> None:
        self.assertEqual(apply_async.call_count, times)
        self.assertEqual(apply_async.call_args.kwargs["args"][0], self.org.pk)
        self.assertEqual(apply_async.call_args.kwargs["countdown"], 5)

    def test_admin_team_views_enqueue(self) -> None:
        requests = [
            ("post", reverse("add_org_admin", args=[self.org.pk]), {"user_id": 0}),
            ("delete", reverse("remove_org_admin", args=[self.org.pk, 0]), None),
            ("post", reverse("add_org_staff", args=[self.org.pk]), {"user_id": 0}),
            ("delete", reverse("remove_org_staff", args=[self.org.pk, 0]), None),
        ]
        for method, url, body in requests:
            with self.subTest(url=url):
                self._clear_pending()
                url = url.replace("/0/", f"/{self.member.pk}/")
                if body:
                    body = {"user_id": self.member.pk}
                before = self._row().sync_generation
                with mock.patch(APPLY) as apply_async:
                    with self.captureOnCommitCallbacks(execute=True):
                        response = getattr(self.api, method)(url, body, format="json")
                self.assertEqual(response.status_code, 200, response.content)
                self._assert_enqueued(apply_async)
                self.assertGreater(self._row().sync_generation, before)
                self.assertEqual(self._row().sync_state, "queued")

    def test_m2m_receiver_forward_and_reverse(self) -> None:
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                self.org.staff.add(self.member)
            self._assert_enqueued(apply_async)
            self._clear_pending()
            with self.captureOnCommitCallbacks(execute=True):
                self.member.staff_organizations.remove(self.org)
            self._assert_enqueued(apply_async, 2)
            self._clear_pending()
            self.member.admin_organizations.add(self.org)
            with self.captureOnCommitCallbacks(execute=True):
                self.member.admin_organizations.clear()
            self.assertEqual(apply_async.call_count, 3)

    def test_discord_id_relink_enqueues(self) -> None:
        self.org.staff.add(self.member)
        user = CustomUser.objects.get(pk=self.member.pk)
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                user.save()
            apply_async.assert_not_called()
            with self.captureOnCommitCallbacks(execute=True):
                user.discordId = "500000000000000062"
                user.save()
        self._assert_enqueued(apply_async)

    def test_is_active_change_enqueues(self) -> None:
        self.org.staff.add(self.member)
        user = CustomUser.objects.get(pk=self.member.pk)
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                user.is_active = False
                user.save(update_fields=["is_active"])
        self._assert_enqueued(apply_async)

    def test_unrelated_user_change_does_not_enqueue(self) -> None:
        outsider = CustomUser.objects.get(pk=self.member.pk)
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                outsider.discordId = "500000000000000063"
                outsider.save()
        apply_async.assert_not_called()

    def test_user_deletion_enqueues_orgs_collected_before_delete(self) -> None:
        self.org.staff.add(self.member)
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                CustomUser.objects.get(pk=self.member.pk).delete()
        self._assert_enqueued(apply_async)

    def test_merge_enqueues_both_accounts_orgs(self) -> None:
        other_org = Organization.objects.create(
            name="Other Trigger Org", discord_server_id=GUILD
        )
        DiscordServerManagement.objects.create(
            organization=other_org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=GUILD,
            verified_at=timezone.now(),
        )
        drop = CustomUser.objects.create_user(username="trg_drop", password="x")
        other_org.staff.add(drop)
        self.org.staff.add(self.member)
        with mock.patch("user.discord_accounts.enqueue_on_commit") as hook:
            merge_discord_accounts(self.member, drop)
        org_ids, reason = hook.call_args.args
        self.assertEqual(sorted(org_ids), sorted([self.org.pk, other_org.pk]))
        self.assertEqual(reason, "accounts_merged")

    def test_no_enqueue_when_disabled(self) -> None:
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            state=DiscordServerManagement.State.DISABLED
        )
        with mock.patch(APPLY) as apply_async:
            self.assertFalse(enqueue_management_sync(self.org.pk, "test"))
        apply_async.assert_not_called()
        self.assertEqual(self._row().sync_generation, 0)

    def test_enqueue_while_revoking(self) -> None:
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            state=DiscordServerManagement.State.REVOKING
        )
        with mock.patch(APPLY) as apply_async:
            self.assertTrue(enqueue_management_sync(self.org.pk, "test"))
        self._assert_enqueued(apply_async)

    def test_debounce_and_second_change_after_pending_cleared(self) -> None:
        with mock.patch(APPLY) as apply_async:
            self.assertTrue(enqueue_management_sync(self.org.pk, "a"))
            self.assertFalse(enqueue_management_sync(self.org.pk, "b"))
            self.assertEqual(self._row().sync_generation, 2)
            self._clear_pending()
            self.assertTrue(enqueue_management_sync(self.org.pk, "c"))
        self.assertEqual(apply_async.call_count, 2)

    def test_failed_publish_deletes_pending_key(self) -> None:
        with mock.patch(APPLY, side_effect=RuntimeError("broker down")):
            self.assertFalse(enqueue_management_sync(self.org.pk, "test"))
        self.assertIsNone(cache.get(pending_key(self.org.pk)))
        self.assertNotEqual(self._row().sync_state, "queued")
        with mock.patch(APPLY) as apply_async:
            self.assertTrue(enqueue_management_sync(self.org.pk, "test"))
        apply_async.assert_called_once()

    def test_roster_view_has_one_generation_change(self) -> None:
        before = self._row().sync_generation
        with mock.patch(APPLY) as publish:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.api.post(
                    reverse("add_org_admin", args=[self.org.pk]),
                    {"user_id": self.member.pk},
                    format="json",
                )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._row().sync_generation, before + 1)
        self._assert_enqueued(publish)

    def test_owner_save_without_m2m_enqueues(self) -> None:
        self.org.owner = self.admin
        before = self._row().sync_generation
        with mock.patch(APPLY) as publish:
            with self.captureOnCommitCallbacks(execute=True):
                self.org.save(update_fields=["owner"])
        self.assertEqual(self._row().sync_generation, before + 1)
        self._assert_enqueued(publish)

    def test_ownership_transfer_enqueues(self) -> None:
        with mock.patch(APPLY) as publish:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.api.post(
                    reverse("transfer_org_ownership", args=[self.org.pk]),
                    {"user_id": self.admin.pk},
                    format="json",
                )
        self.assertEqual(response.status_code, 200, response.content)
        self._assert_enqueued(publish)


class ManagementStatePayloadTests(TestCase):
    def _list_queries(self, path: str) -> int:
        with CaptureQueriesContext(connection) as queries:
            response = APIClient().get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            sum("discordbot_discordservermanagement" in q["sql"] for q in queries), 1
        )
        self.assertTrue(
            all(
                row["discord_management_state"] == "disabled" for row in response.json()
            )
        )
        return len(queries)

    def _org(self, name: str) -> Organization:
        org = Organization.objects.create(name=name)
        DiscordServerManagement.objects.create(organization=org)
        return org

    def test_list_query_count_does_not_grow_with_managed_orgs(self) -> None:
        self._org("State Org 1")
        one = self._list_queries("/api/organizations/?page_case=one")
        for i in range(2, 6):
            self._org(f"State Org {i}")
        many = self._list_queries("/api/organizations/?page_case=many")
        self.assertEqual(many, one)

    def test_detail_state_is_fresh_after_cached_payload(self) -> None:
        org = self._org("Fresh State Org")
        path = f"/api/organizations/{org.pk}/"
        self.assertEqual(
            APIClient().get(path).json()["discord_management_state"], "disabled"
        )
        DiscordServerManagement.objects.filter(organization=org).update(
            state=DiscordServerManagement.State.ENABLED
        )
        self.assertEqual(
            APIClient().get(path).json()["discord_management_state"], "enabled"
        )

    def test_list_state_is_fresh_and_missing_management_defaults_disabled(self) -> None:
        org = self._org("Changing List State")
        missing = Organization.objects.create(name="No Management State")
        path = "/api/organizations/?page_case=fresh"
        before = {
            row["pk"]: row["discord_management_state"]
            for row in APIClient().get(path).json()
        }
        self.assertEqual(before[org.pk], "disabled")
        self.assertEqual(before[missing.pk], "disabled")
        DiscordServerManagement.objects.filter(organization=org).update(
            state=DiscordServerManagement.State.ENABLED
        )
        after = {
            row["pk"]: row["discord_management_state"]
            for row in APIClient().get(path).json()
        }
        self.assertEqual(after[org.pk], "enabled")
        self.assertEqual(after[missing.pk], "disabled")


@override_settings(CACHES=LOCMEM)
class RefreshBaselineTriggerTests(ManagementSyncTriggerTests):
    def test_discord_id_change_back_after_refresh_enqueues(self) -> None:
        self.org.staff.add(self.member)
        original = self.member.discordId
        user = CustomUser.objects.get(pk=self.member.pk)
        CustomUser.objects.filter(pk=user.pk).update(discordId="500000000000000064")
        user.refresh_from_db()
        self._clear_pending()
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                user.discordId = original
                user.save(update_fields=["discordId"])
        self._assert_enqueued(apply_async)

    def test_owner_change_back_after_refresh_enqueues(self) -> None:
        org = Organization.objects.get(pk=self.org.pk)
        Organization.objects.filter(pk=org.pk).update(owner=self.admin)
        org.refresh_from_db()
        self._clear_pending()
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                org.owner = self.owner
                org.save(update_fields=["owner"])
        self._assert_enqueued(apply_async)

    def test_active_change_back_after_refresh_enqueues(self) -> None:
        self.org.staff.add(self.member)
        user = CustomUser.objects.get(pk=self.member.pk)
        CustomUser.objects.filter(pk=user.pk).update(is_active=False)
        user.refresh_from_db()
        self._clear_pending()
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                user.is_active = True
                user.save(update_fields=["is_active"])
        self._assert_enqueued(apply_async)
