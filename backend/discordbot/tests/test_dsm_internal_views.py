from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models import (
    DiscordManagedCategory,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.server_management.constants import (
    org_lease_key,
    pending_key,
)
from discordbot.server_management.internal_schemas import (
    GenerationResponse,
    LeaseResponse,
    OrgList,
    RevocationPlan,
    SyncPlan,
    SyncResultResponse,
)
from org.models import Organization, OrgLog

INTERNAL_TOKEN = "test-token"
LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_dsm_internal_views",
    }
}
GUILD = "100000000000000021"
OTHER_GUILD = "100000000000000022"
ADMIN_ROLE = "400000000000000021"
STAFF_ROLE = "400000000000000022"
CATEGORY = "200000000000000021"
REMOVING = "200000000000000022"

INTERNAL_ROUTE_NAMES: list[tuple[str, str, dict[str, Any]]] = [
    ("get", "internal_dsm_orgs", {}),
    ("post", "internal_dsm_lease", {"org_id": 1}),
    ("delete", "internal_dsm_lease_release", {"org_id": 1, "lease_id": "x"}),
    ("get", "internal_dsm_generation", {"org_id": 1}),
    ("get", "internal_dsm_plan", {"org_id": 1}),
    ("post", "internal_dsm_sync_result", {"org_id": 1}),
    ("delete", "internal_dsm_pending", {"org_id": 1}),
    ("get", "internal_dsm_revocation", {"revocation_id": 1}),
    ("post", "internal_dsm_revocation_lease", {"revocation_id": 1}),
    (
        "delete",
        "internal_dsm_revocation_lease_release",
        {"revocation_id": 1, "lease_id": "x"},
    ),
    ("post", "internal_dsm_revocation_result", {"revocation_id": 1}),
]

_next_discord_id = iter(range(500000000000000001, 500000000000099999))


def _user(name: str, *, linked: bool = True, proven: bool = True) -> CustomUser:
    discord_id = str(next(_next_discord_id)) if linked else None
    user = CustomUser.objects.create_user(
        username=name, password="x", discordId=discord_id
    )
    if linked and proven:
        UserSocialAuth.objects.create(user=user, provider="discord", uid=discord_id)
    return user


@override_settings(INTERNAL_SERVICE_TOKEN=INTERNAL_TOKEN, CACHES=LOCMEM)
class InternalViewTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN=INTERNAL_TOKEN)
        self.owner = _user("dsm_owner")
        self.admin = _user("dsm_admin")
        self.staff = _user("dsm_staff")
        self.both = _user("dsm_both")
        self.org = Organization.objects.create(
            name="Internal Org", discord_server_id=GUILD, owner=self.owner
        )
        self.org.admins.add(self.admin, self.both)
        self.org.staff.add(self.staff, self.both)
        self.management = DiscordServerManagement.objects.create(
            organization=self.org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=GUILD,
            verified_at=timezone.now(),
            admin_role_id=ADMIN_ROLE,
            admin_role_origin=DiscordServerManagement.Origin.CREATED,
            staff_role_id=STAFF_ROLE,
            staff_role_origin=DiscordServerManagement.Origin.ADOPTED,
            sync_generation=4,
        )
        self.category = self._category(CATEGORY, DiscordManagedCategory.State.ACTIVE)

    def _category(self, channel_id: str, state: str) -> DiscordManagedCategory:
        return DiscordManagedCategory.objects.create(
            management=self.management,
            guild_id=GUILD,
            channel_id=channel_id,
            state=state,
            origin=DiscordManagedCategory.Origin.CREATED,
        )

    def _call(self, method: str, name: str, body: Any = None, **kw: Any) -> Response:
        url = reverse(name, kwargs=kw)
        return getattr(self.api, method)(url, body, format="json")

    def _plan(self) -> SyncPlan:
        response = self._call("get", "internal_dsm_plan", org_id=self.org.pk)
        self.assertEqual(response.status_code, 200)
        return SyncPlan.model_validate(response.json())

    def _lease(self) -> str:
        response = self._call("post", "internal_dsm_lease", {}, org_id=self.org.pk)
        self.assertEqual(response.status_code, 200)
        lease = LeaseResponse.model_validate(response.json())
        assert lease.lease_id
        return lease.lease_id

    def _result(self, lease_id: str, **extra: Any) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        return {
            "lease_id": lease_id,
            "generation": 4,
            "started_at": now,
            "finished_at": now,
            "state": "ok",
            "summary": {"added": 1},
            "holders_remaining": {"admin": 0, "staff": 0},
            **extra,
        }

    def _post_result(self, lease_id: str, **extra: Any) -> Response:
        return self._call(
            "post",
            "internal_dsm_sync_result",
            self._result(lease_id, **extra),
            org_id=self.org.pk,
        )

    def _row(self) -> DiscordServerManagement:
        return DiscordServerManagement.objects.get(pk=self.management.pk)

    def test_plan_owner_and_admins_to_admin_staff_minus_admins(self) -> None:
        plan = self._plan()
        self.assertTrue(plan.available)
        self.assertEqual(
            set(plan.desired_admin),
            {self.owner.discordId, self.admin.discordId, self.both.discordId},
        )
        self.assertEqual(plan.desired_staff, [self.staff.discordId])
        self.assertEqual(plan.generation, 4)
        self.assertEqual(plan.admin_role_id, ADMIN_ROLE)
        self.assertEqual(plan.admin_allow, self.management.admin_allow())

    def test_plan_excludes_inactive_and_unlinked(self) -> None:
        inactive = _user("dsm_inactive")
        inactive.is_active = False
        inactive.save()
        unlinked = _user("dsm_unlinked", linked=False)
        self.org.staff.add(inactive, unlinked)
        plan = self._plan()
        self.assertNotIn(inactive.discordId, plan.desired_staff)
        self.assertEqual(plan.skipped_unlinked, [unlinked.pk])

    def test_plan_button_claim_link_is_skipped_unverified(self) -> None:
        claimed = _user("dsm_claimed", proven=False)
        self.org.admins.add(claimed)
        plan = self._plan()
        self.assertNotIn(claimed.discordId, plan.desired_admin)
        self.assertEqual(plan.skipped_unverified_link, [claimed.pk])

    def test_plan_excludes_user_deactivated_by_queryset_update(self) -> None:
        self.assertIn(self.staff.discordId, self._plan().desired_staff)
        CustomUser.objects.filter(pk=self.staff.pk).update(is_active=False)
        self.assertNotIn(self.staff.discordId, self._plan().desired_staff)

    def test_plan_empty_sets_while_revoking(self) -> None:
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            state=DiscordServerManagement.State.REVOKING,
            guild_id=OTHER_GUILD,
        )
        plan = self._plan()
        self.assertTrue(plan.available)
        self.assertEqual(plan.state, "revoking")
        self.assertEqual(plan.guild_id, OTHER_GUILD)
        self.assertEqual(plan.desired_admin, [])
        self.assertEqual(plan.desired_staff, [])

    def test_plan_unavailable_when_disabled_or_stale(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(
            discord_server_id=OTHER_GUILD
        )
        self.assertFalse(self._plan().available)
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            state=DiscordServerManagement.State.DISABLED
        )
        self.assertFalse(self._plan().available)

    def test_plan_includes_removing_categories(self) -> None:
        self._category(REMOVING, DiscordManagedCategory.State.REMOVING)
        self._category("200000000000000029", DiscordManagedCategory.State.MISSING)
        plan = self._plan()
        self.assertEqual(
            [(c.channel_id, c.state) for c in plan.categories],
            [(CATEGORY, "active"), (REMOVING, "removing")],
        )

    def test_lease_acquire_held_release(self) -> None:
        lease_id = self._lease()
        self.assertEqual(self._row().sync_state, "running")
        held = self._call("post", "internal_dsm_lease", {}, org_id=self.org.pk)
        self.assertEqual(held.status_code, 409)
        self.assertFalse(LeaseResponse.model_validate(held.json()).acquired)
        self._call(
            "delete", "internal_dsm_lease_release", org_id=self.org.pk, lease_id="other"
        )
        self.assertEqual(cache.get(org_lease_key(self.org.pk)), lease_id)
        released = self._call(
            "delete",
            "internal_dsm_lease_release",
            org_id=self.org.pk,
            lease_id=lease_id,
        )
        self.assertEqual(released.status_code, 204)
        self.assertIsNone(cache.get(org_lease_key(self.org.pk)))

    def test_stale_lease_result_409(self) -> None:
        self._lease()
        response = self._post_result("not-the-lease")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self._row().last_sync_summary, {})

    def test_result_older_generation_stored_and_requeued(self) -> None:
        lease_id = self._lease()
        response = self._post_result(lease_id, generation=3)
        self.assertEqual(response.status_code, 200)
        body = SyncResultResponse.model_validate(response.json())
        self.assertTrue(body.requeue)
        row = self._row()
        self.assertEqual(row.last_sync_summary["added"], 1)
        self.assertEqual(row.sync_state, "queued")

    def test_result_sets_terminal_state_unless_pending(self) -> None:
        lease_id = self._lease()
        self._post_result(lease_id, state="partial")
        self.assertEqual(self._row().sync_state, "partial")
        cache.set(pending_key(self.org.pk), 1, 60)
        self._post_result(lease_id)
        self.assertEqual(self._row().sync_state, "queued")

    def test_revoking_to_disabled_only_at_zero_holders(self) -> None:
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            state=DiscordServerManagement.State.REVOKING
        )
        lease_id = self._lease()
        self._post_result(lease_id, holders_remaining={"admin": 1, "staff": 0})
        self.assertEqual(self._row().state, "revoking")
        self.assertEqual(
            self._row().last_sync_summary["holders_remaining"],
            {"admin": 1, "staff": 0},
        )
        self._post_result(lease_id, holders_remaining=None)
        self.assertEqual(self._row().state, "revoking")
        self._post_result(lease_id, generation=3)
        self.assertEqual(self._row().state, "revoking")
        response = self._post_result(lease_id)
        self.assertEqual(
            SyncResultResponse.model_validate(response.json()).state, "disabled"
        )
        self.assertEqual(self._row().state, "disabled")

    def test_role_and_category_missing_flags(self) -> None:
        lease_id = self._lease()
        self._post_result(
            lease_id,
            role_missing={"admin": True, "staff": False},
            categories=[{"channel_id": CATEGORY, "state": "missing"}],
        )
        row = self._row()
        self.assertTrue(row.admin_role_missing)
        self.assertFalse(row.staff_role_missing)
        self.category.refresh_from_db()
        self.assertEqual(self.category.state, "missing")

    def test_stale_result_does_not_mark_replacement_role_missing(self) -> None:
        lease_id = self._lease()
        self._post_result(
            lease_id, generation=3, role_missing={"admin": True, "staff": True}
        )
        row = self._row()
        self.assertFalse(row.admin_role_missing)
        self.assertFalse(row.staff_role_missing)

    def test_applied_category_records_error(self) -> None:
        lease_id = self._lease()
        self._post_result(
            lease_id,
            categories=[
                {
                    "channel_id": CATEGORY,
                    "state": "applied",
                    "error": {"failed_channel_ids": ["1"]},
                }
            ],
        )
        self.category.refresh_from_db()
        self.assertIsNotNone(self.category.last_applied_at)
        self.assertEqual(self.category.last_apply_error, {"failed_channel_ids": ["1"]})

    def test_removing_category_deleted_only_when_confirmed(self) -> None:
        removing = self._category(REMOVING, DiscordManagedCategory.State.REMOVING)
        lease_id = self._lease()
        self._post_result(lease_id, categories=[])
        self.assertTrue(DiscordManagedCategory.objects.filter(pk=removing.pk).exists())
        self._post_result(
            lease_id,
            categories=[
                {"channel_id": REMOVING, "state": "removed"},
                {"channel_id": CATEGORY, "state": "removed"},
            ],
        )
        self.assertFalse(DiscordManagedCategory.objects.filter(pk=removing.pk).exists())
        self.assertTrue(
            DiscordManagedCategory.objects.filter(pk=self.category.pk).exists()
        )

    def test_sync_failed_orglog_only_on_ok_to_failed(self) -> None:
        lease_id = self._lease()

        def failed_logs() -> int:
            return (
                OrgLog.objects.nocache()
                .filter(organization=self.org, action="discord_sync_failed")
                .count()
            )

        self._post_result(lease_id, state="failed", summary={"reason": "bot_missing"})
        self.assertEqual(failed_logs(), 0)
        self._post_result(lease_id, state="ok")
        self._post_result(lease_id, state="failed", summary={"reason": "bot_missing"})
        self.assertEqual(failed_logs(), 1)
        self._post_result(lease_id, state="failed", summary={"reason": "bot_missing"})
        self.assertEqual(failed_logs(), 1)

    def test_result_invalidates_role_and_channel_caches(self) -> None:
        cache.set(f"discord_roles_{GUILD}", ["cached"], 60)
        cache.set(f"discord_channels_{GUILD}", ["cached"], 60)
        cache.set(f"discord_channels_voice_{GUILD}", ["cached"], 60)
        lease_id = self._lease()
        with (
            mock.patch(
                "discordbot.server_management.internal_views.invalidate_guild_snapshots"
            ) as snapshots,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self._post_result(lease_id)
        self.assertIsNone(cache.get(f"discord_roles_{GUILD}"))
        self.assertIsNone(cache.get(f"discord_channels_{GUILD}"))
        self.assertIsNone(cache.get(f"discord_channels_voice_{GUILD}"))
        snapshots.assert_called_once_with(GUILD)

    def test_orgs_list_enabled_fresh_and_revoking_plus_revocations(self) -> None:
        stale = Organization.objects.create(name="Stale", discord_server_id=GUILD)
        DiscordServerManagement.objects.create(
            organization=stale,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=OTHER_GUILD,
            verified_at=timezone.now(),
        )
        revoking = Organization.objects.create(name="Revoking", discord_server_id="")
        DiscordServerManagement.objects.create(
            organization=revoking,
            state=DiscordServerManagement.State.REVOKING,
            guild_id=OTHER_GUILD,
        )
        disabled = Organization.objects.create(name="Off", discord_server_id=GUILD)
        DiscordServerManagement.objects.create(organization=disabled, guild_id=GUILD)
        pending = self._revocation()
        blocked = self._revocation(state=DiscordRoleRevocation.State.BLOCKED)
        self._revocation(state=DiscordRoleRevocation.State.DONE)
        missing_due = self._revocation(
            state=DiscordRoleRevocation.State.BOT_MISSING,
            retry_after=timezone.now() - timedelta(seconds=1),
        )
        self._revocation(
            state=DiscordRoleRevocation.State.BOT_MISSING,
            retry_after=timezone.now() + timedelta(hours=1),
        )
        response = self._call("get", "internal_dsm_orgs")
        listing = OrgList.model_validate(response.json())
        self.assertEqual(listing.org_ids, [self.org.pk, revoking.pk])
        self.assertEqual(
            listing.revocation_ids, [pending.pk, blocked.pk, missing_due.pk]
        )

    def test_bot_missing_result_backs_off_then_plan_is_retryable(self) -> None:
        revocation = self._revocation()
        expected = (timedelta(minutes=30), timedelta(hours=1), timedelta(hours=2))
        for delay in expected:
            lease_id = self._revocation_lease(revocation)
            before = timezone.now()
            response = self._call(
                "post",
                "internal_dsm_revocation_result",
                {"lease_id": lease_id, "state": "bot_missing"},
                revocation_id=revocation.pk,
            )
            self.assertEqual(response.status_code, 200)
            revocation.refresh_from_db()
            self.assertIsNotNone(revocation.retry_after)
            assert revocation.retry_after is not None
            self.assertGreaterEqual(revocation.retry_after, before + delay)
            self.assertLess(
                revocation.retry_after, before + delay + timedelta(minutes=1)
            )
            cache.delete(org_lease_key(self.org.pk))
        plan = RevocationPlan.model_validate(
            self._call(
                "get", "internal_dsm_revocation", revocation_id=revocation.pk
            ).json()
        )
        self.assertTrue(plan.available)
        lease_id = self._revocation_lease(revocation)
        self._call(
            "post",
            "internal_dsm_revocation_result",
            {"lease_id": lease_id, "state": "pending", "holders_remaining": 1},
            revocation_id=revocation.pk,
        )
        revocation.refresh_from_db()
        self.assertIsNone(revocation.retry_after)

    def _revocation(self, **extra: Any) -> DiscordRoleRevocation:
        return DiscordRoleRevocation.objects.create(
            **{
                "org_id": self.org.pk,
                "guild_id": OTHER_GUILD,
                "role_id": ADMIN_ROLE,
                "origin": DiscordRoleRevocation.Origin.CREATED,
                "category_ids": [CATEGORY],
                "delete_role": True,
                "reason": DiscordRoleRevocation.Reason.GUILD_SWITCH,
                **extra,
            }
        )

    def _revocation_lease(self, revocation: DiscordRoleRevocation) -> str:
        response = self._call(
            "post", "internal_dsm_revocation_lease", {}, revocation_id=revocation.pk
        )
        self.assertEqual(response.status_code, 200)
        lease_id = LeaseResponse.model_validate(response.json()).lease_id
        assert lease_id
        return lease_id

    def test_revocation_plan_shape_and_guild(self) -> None:
        revocation = self._revocation()
        response = self._call(
            "get", "internal_dsm_revocation", revocation_id=revocation.pk
        )
        plan = RevocationPlan.model_validate(response.json())
        self.assertTrue(plan.available)
        self.assertEqual(plan.guild_id, OTHER_GUILD)
        self.assertEqual(plan.role_id, ADMIN_ROLE)
        self.assertEqual(plan.category_ids, [CATEGORY])
        self.assertTrue(plan.delete_role)
        self.assertEqual(plan.org_id, self.org.pk)
        revocation.state = DiscordRoleRevocation.State.DONE
        revocation.save()
        response = self._call(
            "get", "internal_dsm_revocation", revocation_id=revocation.pk
        )
        self.assertFalse(RevocationPlan.model_validate(response.json()).available)

    def test_revocation_lease_shares_org_lease_then_own_key(self) -> None:
        revocation = self._revocation()
        org_lease = self._lease()
        held = self._call(
            "post", "internal_dsm_revocation_lease", {}, revocation_id=revocation.pk
        )
        self.assertEqual(held.status_code, 409)
        cache.delete(org_lease_key(self.org.pk))
        self.assertNotEqual(self._revocation_lease(revocation), org_lease)
        self.assertIsNotNone(cache.get(org_lease_key(self.org.pk)))
        orphan = self._revocation(org_id=None)
        self._revocation_lease(orphan)
        self.assertIsNotNone(cache.get(f"dsm_lease:rev:{OTHER_GUILD}:{ADMIN_ROLE}"))

    def test_deleted_org_adopted_revocation_waits_for_running_sync(self) -> None:
        sync_lease = self._lease()
        revocation = self._revocation(
            origin=DiscordRoleRevocation.Origin.ADOPTED, delete_role=False
        )
        Organization.objects.filter(pk=self.org.pk).delete()
        held = self._call(
            "post", "internal_dsm_revocation_lease", {}, revocation_id=revocation.pk
        )
        self.assertEqual(held.status_code, 409)
        self.assertEqual(cache.get(org_lease_key(revocation.org_id)), sync_lease)
        late = self._call(
            "post",
            "internal_dsm_sync_result",
            {
                "lease_id": sync_lease,
                "generation": 4,
                "started_at": timezone.now().isoformat(),
                "finished_at": timezone.now().isoformat(),
                "state": "ok",
            },
            org_id=revocation.org_id,
        )
        self.assertEqual(late.status_code, 404)
        self._call(
            "delete",
            "internal_dsm_lease_release",
            org_id=revocation.org_id,
            lease_id=sync_lease,
        )
        revocation_lease = self._revocation_lease(revocation)
        self.assertEqual(cache.get(org_lease_key(revocation.org_id)), revocation_lease)

    def test_revocation_result_done_bot_missing_blocked_persist(self) -> None:
        for state, holders in (("bot_missing", None), ("blocked", 2), ("done", 0)):
            with self.subTest(state=state):
                revocation = self._revocation()
                lease_id = self._revocation_lease(revocation)
                response = self._call(
                    "post",
                    "internal_dsm_revocation_result",
                    {
                        "lease_id": lease_id,
                        "state": state,
                        "holders_remaining": holders,
                        "error": {"code": state},
                    },
                    revocation_id=revocation.pk,
                )
                self.assertEqual(response.status_code, 200)
                revocation.refresh_from_db()
                self.assertEqual(revocation.state, state)
                self.assertEqual(revocation.attempts, 1)
                self.assertEqual(revocation.last_error, {"code": state})
                self.assertEqual(revocation.finished_at is not None, state == "done")
                cache.delete(org_lease_key(self.org.pk))

    def test_revocation_result_done_rejected_without_zero_holders(self) -> None:
        revocation = self._revocation()
        lease_id = self._revocation_lease(revocation)
        for holders in (None, 1):
            response = self._call(
                "post",
                "internal_dsm_revocation_result",
                {"lease_id": lease_id, "state": "done", "holders_remaining": holders},
                revocation_id=revocation.pk,
            )
            self.assertEqual(response.status_code, 400)
        revocation.refresh_from_db()
        self.assertEqual(revocation.state, "pending")
        stale = self._call(
            "post",
            "internal_dsm_revocation_result",
            {"lease_id": "stale", "state": "pending", "holders_remaining": 1},
            revocation_id=revocation.pk,
        )
        self.assertEqual(stale.status_code, 409)

    def test_generation_returns_current(self) -> None:
        response = self._call("get", "internal_dsm_generation", org_id=self.org.pk)
        body = GenerationResponse.model_validate(response.json())
        self.assertEqual((body.generation, body.state), (4, "enabled"))

    def test_pending_delete_clears_debounce_key(self) -> None:
        cache.set(pending_key(self.org.pk), 1, 60)
        response = self._call("delete", "internal_dsm_pending", org_id=self.org.pk)
        self.assertEqual(response.status_code, 204)
        self.assertIsNone(cache.get(pending_key(self.org.pk)))

    def test_auth_required_all_routes(self) -> None:
        anonymous = APIClient()
        for method, name, kwargs in INTERNAL_ROUTE_NAMES:
            with self.subTest(name=name):
                response = getattr(anonymous, method)(
                    reverse(name, kwargs=kwargs), {}, format="json"
                )
                self.assertIn(response.status_code, (401, 403))
