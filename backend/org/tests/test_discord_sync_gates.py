from collections.abc import Callable

from django.db import transaction
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from events.models import Event
from events.signups.ledger import SignupActor
from league.models import League
from org.discord_sync.fence import membership_fence
from org.discord_sync.gates import (
    GrantBlocked,
    check_scoped_grant,
    request_member_check,
    sync_enabled_for,
)
from org.features import FeatureKey, set_org_feature
from org.membership import resolve_or_create_org_user
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipSync,
    OrgLog,
    OrgUser,
)
from org.views import ClaimRequestViewSet
from tournament.models import Tournament
from tournament.serializers.users import serialize_user_with_mmr
from user.discord_accounts import merge_discord_accounts


class MembershipGateTests(TransactionTestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="gate_owner", is_superuser=True)
        self.user = CustomUser.objects.create(
            username="gate_user", discordId="900000000000000011"
        )
        self.org = Organization.objects.create(
            name="Gate org", owner=self.owner, discord_server_id="900000000000000010"
        )
        self.sync = OrgDiscordMembershipSync.objects.create(
            organization=self.org,
            enabled=True,
            generation=7,
            guild_id=self.org.discord_server_id,
        )
        set_org_feature(self.org, FeatureKey.PROMOTION, enabled=True, actor=self.owner)
        self.league = League.objects.create(name="Gate league", organization=self.org)
        self.event = Event.objects.create(
            name="Gate event",
            organization=self.org,
            created_by=self.owner,
            scheduled_at=timezone.now(),
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def inactive(self) -> OrgUser:
        return OrgUser.objects.create(
            organization=self.org,
            user=self.user,
            is_active=False,
            deactivated_at=timezone.now(),
            deactivation_reason="discord_departure",
        )

    def scoped_grants(
        self,
    ) -> dict[str, tuple[Callable[[], Response], Callable[[], bool]]]:
        return {
            "org_staff": (
                lambda: self.client.post(
                    reverse("add_org_staff", args=[self.org.pk]),
                    {"user_id": self.user.pk},
                    format="json",
                ),
                lambda: self.org.staff.filter(pk=self.user.pk).exists(),
            ),
            "promoter": (
                lambda: self.client.post(
                    reverse("org-promoters", args=[self.org.pk]),
                    {"user_id": self.user.pk},
                    format="json",
                ),
                lambda: self.org.promoters.filter(pk=self.user.pk).exists(),
            ),
            "league_admin": (
                lambda: self.client.post(
                    reverse("add_league_admin", args=[self.league.pk]),
                    {"user_id": self.user.pk},
                    format="json",
                ),
                lambda: self.league.admins.filter(pk=self.user.pk).exists(),
            ),
            "league_staff": (
                lambda: self.client.post(
                    reverse("add_league_staff", args=[self.league.pk]),
                    {"user_id": self.user.pk},
                    format="json",
                ),
                lambda: self.league.staff.filter(pk=self.user.pk).exists(),
            ),
            "event_host": (
                lambda: self.client.put(
                    f"/api/events/{self.event.pk}/staff/",
                    {"host_id": self.user.pk, "helper_ids": []},
                    format="json",
                ),
                lambda: Event.objects.nocache().get(pk=self.event.pk).host_id
                == self.user.pk,
            ),
            "event_helper": (
                lambda: self.client.put(
                    f"/api/events/{self.event.pk}/staff/",
                    {"host_id": None, "helper_ids": [self.user.pk]},
                    format="json",
                ),
                lambda: self.event.helpers.filter(pk=self.user.pk).exists(),
            ),
        }

    def test_admin_grant_reactivates_inactive(self) -> None:
        member = self.inactive()
        response = self.client.post(
            reverse("add_org_admin", args=[self.org.pk]),
            {"user_id": self.user.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        member.refresh_from_db()
        self.assertTrue(member.is_active)
        self.assertIsNone(member.deactivated_at)
        self.assertEqual(member.deactivation_reason, "")

    def test_transfer_reactivates_new_owner(self) -> None:
        member = self.inactive()
        response = self.client.post(
            reverse("transfer_org_ownership", args=[self.org.pk]),
            {"user_id": self.user.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        member.refresh_from_db()
        self.assertTrue(member.is_active)

    def test_scoped_grant_to_inactive_returns_inactive_org_member(self) -> None:
        member = self.inactive()
        for label, (grant, exists) in self.scoped_grants().items():
            with self.subTest(label=label):
                response = grant()
                self.assertEqual(response.status_code, 400, response.data)
                self.assertEqual(response.data["code"], "inactive_org_member")
                self.assertFalse(exists())
                member.refresh_from_db()
                self.assertFalse(member.is_active)

    def test_scoped_grant_role_only_discord_user_requires_check(self) -> None:
        for label, (grant, exists) in self.scoped_grants().items():
            with self.subTest(label=label):
                OrgDiscordMembershipCheck.objects.all().delete()
                for _ in range(2):
                    response = grant()
                    self.assertEqual(response.status_code, 409, response.data)
                    self.assertEqual(response.data["code"], "membership_check_required")
                    self.assertFalse(exists())
                    self.assertFalse(
                        OrgUser.objects.filter(
                            user=self.user, organization=self.org
                        ).exists()
                    )
                    with transaction.atomic():
                        check = OrgDiscordMembershipCheck.objects.get(
                            organization=self.org, user=self.user
                        )
                        self.assertEqual(check.generation, 7)
                        self.assertEqual(check.origin, "grant")
                        self.assertIsNone(check.source_epoch)
                        self.assertIsNone(check.baseline_revision)
                        self.assertIsNone(check.claimed_at)

    def test_scoped_grant_no_discord_user_unchanged(self) -> None:
        self.user.discordId = None
        self.user.save(update_fields=["discordId"])
        for label, (grant, exists) in self.scoped_grants().items():
            with self.subTest(label=label):
                response = grant()
                self.assertEqual(response.status_code, 200, response.data)
                self.assertTrue(exists())

    def test_scoped_grant_sync_disabled_unchanged(self) -> None:
        self.sync.enabled = False
        self.sync.save(update_fields=["enabled"])
        for label, (grant, exists) in self.scoped_grants().items():
            with self.subTest(label=label):
                response = grant()
                self.assertEqual(response.status_code, 200, response.data)
                self.assertTrue(exists())

    def test_inactive_scoped_grants_stay_blocked_when_disabled(self) -> None:
        self.sync.enabled = False
        self.sync.save(update_fields=["enabled"])
        self.test_scoped_grant_to_inactive_returns_inactive_org_member()

    def test_event_staff_edit_keeps_existing_inactive_helper(self) -> None:
        self.inactive()
        self.event.helpers.add(self.user)
        response = self.client.put(
            f"/api/events/{self.event.pk}/staff/",
            {"host_id": self.owner.pk, "helper_ids": [self.user.pk]},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            Event.objects.nocache().get(pk=self.event.pk).host_id, self.owner.pk
        )
        self.assertFalse(
            OrgUser.objects.get(organization=self.org, user=self.user).is_active
        )

    def test_scoped_gate_requests_check_without_claim_baseline(self) -> None:
        with membership_fence(self.org.pk):
            with self.assertRaises(GrantBlocked) as caught:
                check_scoped_grant(self.org, self.user)
            self.assertEqual(caught.exception.code, "membership_check_required")
        check = OrgDiscordMembershipCheck.objects.get(organization=self.org)
        self.assertEqual(check.generation, 7)
        self.assertIsNone(check.baseline_revision)
        self.assertIsNone(check.source_epoch)
        self.assertIsNone(check.claimed_at)
        self.assertIsNone(check.claimed_until)

    def test_pending_check_refreshes_generation_without_claiming(self) -> None:
        first = request_member_check(self.org, self.user, origin="grant")
        self.sync.generation += 1
        self.sync.save(update_fields=["generation"])
        second = request_member_check(self.org, self.user, origin="grant")
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.generation, self.sync.generation)
        self.assertIsNone(second.source_epoch)
        self.assertIsNone(second.baseline_revision)
        self.assertIsNone(second.claimed_at)
        self.assertIsNone(second.claimed_until)
        self.assertTrue(sync_enabled_for(self.org.pk))
        self.sync.enabled = False
        self.sync.save(update_fields=["enabled"])
        self.assertFalse(sync_enabled_for(self.org.pk))

    def manual_add(self) -> Response:
        return self.client.post(
            reverse("add_org_member", args=[self.org.pk]),
            {"user_id": self.user.pk},
            format="json",
        )

    def test_manual_add_reactivates_when_disabled(self) -> None:
        member = self.inactive()
        self.sync.enabled = False
        self.sync.save(update_fields=["enabled"])
        response = self.manual_add()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["reactivated"])
        member.refresh_from_db()
        self.assertTrue(member.is_active)

    def test_manual_add_blocked_when_enabled(self) -> None:
        member = self.inactive()
        for _ in range(2):
            response = self.manual_add()
            self.assertEqual(response.status_code, 409, response.data)
        member.refresh_from_db()
        self.assertFalse(member.is_active)
        self.assertEqual(
            OrgDiscordMembershipCheck.objects.filter(
                organization=self.org, origin="grant"
            ).count(),
            1,
        )

    def test_manual_add_new_member_unchanged_when_enabled(self) -> None:
        response = self.manual_add()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn("reactivated", response.data)
        self.assertTrue(
            OrgUser.objects.get(organization=self.org, user=self.user).is_active
        )
        self.assertFalse(OrgDiscordMembershipCheck.objects.exists())

    def test_manual_add_duplicate_active_still_400(self) -> None:
        OrgUser.objects.create(organization=self.org, user=self.user)
        self.assertEqual(self.manual_add().status_code, 400)

    def test_implicit_paths_do_not_reactivate(self) -> None:
        member = self.inactive()
        tournament = Tournament.objects.create(
            name="Gate tournament", league=self.league, date_played=timezone.now()
        )
        paths = {
            "resolver": lambda: resolve_or_create_org_user(self.user, self.org),
            "csv": lambda: self.client.post(
                reverse("import_csv_org", args=[self.org.pk]),
                {"rows": [{"discord_id": self.user.discordId}]},
                format="json",
            ),
            "tournament_signal": lambda: tournament.users.add(self.user),
            "serializer": lambda: serialize_user_with_mmr(self.user, tournament),
            "league_member": lambda: self.client.post(
                reverse("add_league_member", args=[self.league.pk]),
                {"user_id": self.user.pk},
                format="json",
            ),
        }
        for label, action in paths.items():
            with self.subTest(label=label):
                action()
                member.refresh_from_db()
                self.assertFalse(member.is_active)
                self.assertEqual(member.deactivation_reason, "discord_departure")

    def test_merge_preserves_active_if_either(self) -> None:
        for merge_kind in ("discord", "claim"):
            for keep_active, drop_active in (
                (False, True),
                (True, False),
                (False, False),
            ):
                with self.subTest(kind=merge_kind, keep=keep_active, drop=drop_active):
                    keep = CustomUser.objects.create(
                        username=f"keep_{merge_kind}_{keep_active}_{drop_active}"
                    )
                    drop = CustomUser.objects.create(
                        username=f"drop_{merge_kind}_{keep_active}_{drop_active}"
                    )
                    keep_member = OrgUser.objects.create(
                        organization=self.org,
                        user=keep,
                        is_active=keep_active,
                        deactivated_at=None if keep_active else timezone.now(),
                        deactivation_reason="" if keep_active else "discord_departure",
                    )
                    OrgUser.objects.create(
                        organization=self.org, user=drop, is_active=drop_active
                    )
                    if merge_kind == "discord":
                        merge_discord_accounts(keep, drop)
                    else:
                        with transaction.atomic():
                            ClaimRequestViewSet()._merge_profiles(
                                keep, drop, actor=SignupActor.system()
                            )
                    keep_member.refresh_from_db()
                    self.assertEqual(keep_member.is_active, keep_active or drop_active)
                    if keep_member.is_active:
                        self.assertIsNone(keep_member.deactivated_at)
                        self.assertEqual(keep_member.deactivation_reason, "")

    def _merge(self, kind: str, keep: CustomUser, drop: CustomUser) -> None:
        if kind == "discord":
            merge_discord_accounts(keep, drop)
            return
        with transaction.atomic():
            ClaimRequestViewSet()._merge_profiles(
                keep, drop, actor=SignupActor.system()
            )

    def test_merge_into_departed_discord_member_requests_check(self) -> None:
        for kind in ("discord", "claim"):
            with self.subTest(kind=kind):
                OrgUser.objects.filter(user=self.user).delete()
                OrgDiscordMembershipCheck.objects.all().delete()
                member = self.inactive()
                drop = CustomUser.objects.create(username=f"departed_drop_{kind}")
                OrgUser.objects.create(organization=self.org, user=drop)
                self.org.promoters.add(drop)
                self._merge(kind, self.user, drop)
                member.refresh_from_db()
                self.assertFalse(member.is_active)
                self.assertEqual(member.deactivation_reason, "discord_departure")
                self.assertFalse(self.org.promoters.filter(pk=self.user.pk).exists())
                check = OrgDiscordMembershipCheck.objects.get(
                    organization=self.org, state="pending"
                )
                self.assertEqual(check.origin, "grant")
                self.assertEqual(check.user_id, self.user.pk)
                self.assertEqual(check.discord_id, self.user.discordId)

    def test_merge_reactivation_is_audited(self) -> None:
        self.sync.enabled = False
        self.sync.save(update_fields=["enabled"])
        for kind in ("discord", "claim"):
            with self.subTest(kind=kind):
                OrgUser.objects.filter(user=self.user).delete()
                member = self.inactive()
                drop = CustomUser.objects.create(username=f"audited_drop_{kind}")
                OrgUser.objects.create(organization=self.org, user=drop)
                self._merge(kind, self.user, drop)
                member.refresh_from_db()
                self.assertTrue(member.is_active)
                self.assertTrue(
                    OrgLog.objects.filter(
                        organization=self.org,
                        target_user=self.user,
                        action="discord_sync_reactivated",
                        details__origin="merge",
                    ).exists()
                )
                self.assertFalse(OrgDiscordMembershipCheck.objects.exists())
