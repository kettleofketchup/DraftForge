from unittest.mock import patch
from uuid import uuid4

from django.db import transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from app.models import CustomUser
from config.promotion_sync import (
    OrgPromotionBinding,
    PromotionAdaptorConfig,
    PromotionSyncConfig,
)
from events.models import Event, EventSignup
from league.models import League, LeagueUser
from org.api_connections.mmr_delivery import enqueue_mmr_delivery
from org.discord_sync.fence import membership_fence
from org.discord_sync.lifecycle import (
    activate_membership,
    deactivate_membership,
    ensure_active_for_protected,
    is_protected,
)
from org.features import FeatureKey, set_org_feature
from org.integration.dispatch import dispatch_due
from org.integration.receipts import canonical_receipt_hash
from org.models import (
    AttendanceOutcome,
    ContributionEntry,
    Organization,
    OrgApiConnection,
    OrgApiMmrDelivery,
    OrgLog,
    OrgMmrSyncState,
    OrgUser,
    OrgUserGameMmr,
    PromoSend,
)
from org.models_promotion_sync import OutboxState, PromotionContactOutbox
from tournament.models import Team

GUILD = "900000000000000001"
REFRESH = "org.discord_sync.downstream.refresh_members_eligibility"


class MembershipLifecycleTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="sync_owner")
        self.org = Organization.objects.create(name="Sync lifecycle", owner=self.owner)
        self.user = CustomUser.objects.create(
            username="sync_member", discordId="900000000000000002"
        )
        self.member = OrgUser.objects.create(
            organization=self.org, user=self.user, guild_nickname="Old nick"
        )

    def depart(self, user: CustomUser | None = None) -> str:
        with membership_fence(self.org.pk):
            return deactivate_membership(
                self.org, user or self.user, run_id=None, generation=7
            )

    def test_deactivate_preserves_history(self) -> None:
        league = League.objects.create(name="Sync league", organization=self.org)
        event = Event.objects.create(
            name="Sync event",
            organization=self.org,
            created_by=self.owner,
            scheduled_at=timezone.now(),
        )
        signup = EventSignup.objects.create(event=event, user=self.user)
        team = Team.objects.create(name="Historical team")
        team.members.add(self.user)
        rows = [
            OrgUserGameMmr.objects.create(org_user=self.member, game_type=1, mmr=3500),
            ContributionEntry.objects.create(
                org_user=self.member,
                organization=self.org,
                kind="manual",
                points=3,
                occurred_at=timezone.now(),
            ),
            AttendanceOutcome.objects.create(
                org_user=self.member,
                organization=self.org,
                event=event,
                event_name=event.name,
                event_starts_at=timezone.now(),
                signup=signup,
                outcome="attended",
                source="manual",
            ),
            LeagueUser.objects.create(
                user=self.user, org_user=self.member, league=league
            ),
            OrgMmrSyncState.objects.create(
                org_user=self.member, game_type=1, value=3500
            ),
            signup,
            team,
        ]
        before = [(type(row), row.pk) for row in rows]
        self.assertEqual(self.depart(), "deactivated")
        for model, pk in before:
            self.assertTrue(model.objects.filter(pk=pk).exists())
        self.assertTrue(team.members.filter(pk=self.user.pk).exists())
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_active)
        self.assertEqual(self.member.deactivation_reason, "discord_departure")
        self.assertIsNotNone(self.member.deactivated_at)
        self.assertIsNone(self.member.guild_nickname)

    def test_deactivate_revokes_staff_and_promoters_only(self) -> None:
        self.org.staff.add(self.user)
        self.org.promoters.add(self.user)
        other = Organization.objects.create(name="Other org")
        other.staff.add(self.user)
        other.promoters.add(self.user)
        league = League.objects.create(name="Roles league", organization=self.org)
        league.admins.add(self.user)
        league.staff.add(self.user)
        event = Event.objects.create(
            name="Roles event",
            organization=self.org,
            created_by=self.owner,
            scheduled_at=timezone.now(),
        )
        event.helpers.add(self.user)
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=["is_staff", "is_superuser"])
        self.depart()
        self.assertFalse(self.org.staff.filter(pk=self.user.pk).exists())
        self.assertFalse(self.org.promoters.filter(pk=self.user.pk).exists())
        for roles in (
            other.staff,
            other.promoters,
            league.admins,
            league.staff,
            event.helpers,
        ):
            self.assertTrue(roles.filter(pk=self.user.pk).exists())
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_staff)
        self.assertTrue(self.user.is_superuser)
        log = OrgLog.objects.get(action="discord_sync_deactivated")
        self.assertIsNone(log.actor_id)
        self.assertEqual(log.details["revoked"], {"staff": 1, "promoters": 1})
        self.assertEqual(log.details["generation"], 7)

    def test_owner_and_admin_protected(self) -> None:
        owner_member = OrgUser.objects.create(organization=self.org, user=self.owner)
        self.org.admins.add(self.user)
        for user, member in ((self.owner, owner_member), (self.user, self.member)):
            with self.subTest(user=user.pk):
                self.assertEqual(self.depart(user), "protected")
                member.refresh_from_db()
                self.assertTrue(member.is_active)
        self.assertEqual(OrgLog.objects.count(), 0)

    def test_protection_ignores_stale_owner_and_admin_cache(self) -> None:
        self.assertFalse(is_protected(self.org.pk, self.user.pk))
        self.org.admins.add(self.user)
        self.assertTrue(is_protected(self.org.pk, self.user.pk))
        self.org.admins.remove(self.user)
        Organization.objects.filter(pk=self.org.pk).update(owner=self.user)
        self.assertEqual(self.depart(), "protected")

    def test_site_superuser_not_protected(self) -> None:
        self.user.is_superuser = True
        self.user.save(update_fields=["is_superuser"])
        self.assertEqual(self.depart(), "deactivated")

    def test_rejoin_reactivates_same_pk_without_roles(self) -> None:
        joined_at = self.member.joined_at
        self.org.staff.add(self.user)
        self.org.promoters.add(self.user)
        self.depart()
        with membership_fence(self.org.pk):
            member, transition = activate_membership(
                self.org, self.user, origin="discord", nickname="New nick"
            )
        self.assertEqual(transition, "reactivated")
        self.assertEqual(member.pk, self.member.pk)
        self.assertEqual(member.joined_at, joined_at)
        self.assertTrue(member.is_active)
        self.assertIsNone(member.deactivated_at)
        self.assertEqual(member.deactivation_reason, "")
        self.assertEqual(member.guild_nickname, "New nick")
        self.assertFalse(self.org.staff.filter(pk=self.user.pk).exists())
        self.assertFalse(self.org.promoters.filter(pk=self.user.pk).exists())

    def test_tombstone_for_role_only_user(self) -> None:
        role_only = CustomUser.objects.create(username="role_only")
        self.org.staff.add(role_only)
        with (
            patch(REFRESH) as refresh,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(self.depart(role_only), "tombstoned")
        refresh.assert_not_called()
        member = OrgUser.objects.get(user=role_only, organization=self.org)
        self.assertFalse(member.is_active)
        self.assertFalse(OrgLog.objects.filter(action="discord_sync_added").exists())
        self.assertFalse(self.org.staff.filter(pk=role_only.pk).exists())

    def test_departure_refreshes_member_eligibility_after_commit(self) -> None:
        with patch(REFRESH) as refresh:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                self.depart()
            refresh.assert_not_called()
            for callback in callbacks:
                callback()
        [members] = refresh.call_args.args
        self.assertEqual([m.pk for m in members], [self.member.pk])

    def test_replay_is_idempotent_single_log(self) -> None:
        self.assertEqual(self.depart(), "deactivated")
        self.member.refresh_from_db()
        departed_at = self.member.deactivated_at
        self.assertEqual(self.depart(), "unchanged")
        self.member.refresh_from_db()
        self.assertEqual(self.member.deactivated_at, departed_at)
        self.assertEqual(
            OrgLog.objects.filter(action="discord_sync_deactivated").count(), 1
        )

    def test_add_and_repeated_activation(self) -> None:
        user = CustomUser.objects.create(username="new_member")
        with membership_fence(self.org.pk):
            member, transition = activate_membership(self.org, user, origin="discord")
            again, replay = activate_membership(self.org, user, origin="discord")
        self.assertEqual(transition, "added")
        self.assertEqual(replay, "unchanged")
        self.assertEqual(member.pk, again.pk)
        self.assertEqual(OrgLog.objects.filter(action="discord_sync_added").count(), 1)

    def test_protected_grant_reactivates_but_ordinary_user_does_not(self) -> None:
        self.depart()
        with membership_fence(self.org.pk):
            self.assertEqual(
                ensure_active_for_protected(self.org, self.user), "unchanged"
            )
            self.org.admins.add(self.user)
            self.assertEqual(
                ensure_active_for_protected(self.org, self.user), "reactivated"
            )
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_protected_departure_repairs_existing_inactive_member(self) -> None:
        self.depart()
        self.org.admins.add(self.user)
        self.assertEqual(self.depart(), "protected")
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_lifecycle_requires_org_fence(self) -> None:
        with self.assertRaises(RuntimeError):
            deactivate_membership(self.org, self.user, run_id=None, generation=7)
        with self.assertRaises(RuntimeError):
            activate_membership(self.org, self.user, origin="discord")
        other = Organization.objects.create(name="Wrong fence")
        with membership_fence(other.pk), self.assertRaises(RuntimeError):
            ensure_active_for_protected(self.org, self.user)

    def test_rollback_has_no_membership_effect(self) -> None:
        with self.assertRaises(ValueError):
            with membership_fence(self.org.pk):
                deactivate_membership(self.org, self.user, run_id=None, generation=7)
                raise ValueError("abort")
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)
        self.assertEqual(OrgLog.objects.count(), 0)

    def test_downstream_invalidates_after_commit(self) -> None:
        self.assertTrue(OrgUser.objects.cache().get(pk=self.member.pk).is_active)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.depart()
        self.assertTrue(callbacks)
        self.assertFalse(OrgUser.objects.cache().get(pk=self.member.pk).is_active)

    def test_mmr_delivery_skipped_for_inactive_even_with_stale_relation(self) -> None:
        set_org_feature(self.org, FeatureKey.MMR_SYNC, enabled=True, actor=None)
        connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="Synthetic ratings",
            enabled=True,
            mmr_push_enabled=True,
            outbound_base_url="https://ratings.example",
            outbound_auth="none",
            outbound_authorizer=self.owner,
        )
        state = OrgMmrSyncState.objects.create(
            org_user=self.member, game_type=1, value=3500, revision=1
        )
        with transaction.atomic():
            self.assertIsNotNone(
                enqueue_mmr_delivery(connection, state, origin_connection_id=None)
            )
        state = OrgMmrSyncState.objects.select_related("org_user").get(pk=state.pk)
        self.depart()
        state.revision = 2
        with transaction.atomic():
            self.assertIsNone(
                enqueue_mmr_delivery(connection, state, origin_connection_id=None)
            )
        state.refresh_from_db()
        self.assertEqual((state.value, state.revision), (3500, 1))
        self.assertEqual(OrgApiMmrDelivery.objects.count(), 1)


class InactiveOutboxTests(TransactionTestCase):
    def test_outbox_rechecks_activity(self) -> None:
        owner = CustomUser.objects.create(username="outbox_owner")
        recipient = CustomUser.objects.create(username="outbox_recipient")
        org = Organization.objects.create(name="Outbox sync", owner=owner)
        member = OrgUser.objects.create(organization=org, user=recipient)
        event = Event.objects.create(
            name="Outbox event",
            organization=org,
            created_by=owner,
            scheduled_at=timezone.now(),
        )
        send = PromoSend.objects.create(
            organization=org,
            event=event,
            sender=owner,
            recipient=recipient,
            text="Hello",
        )
        delivery_id = uuid4()
        payload = {
            "delivery_id": str(delivery_id),
            "org_id": str(org.pk),
            "sent_at": "2026-11-30T12:00:00.000000Z",
        }
        row = PromotionContactOutbox.objects.create(
            organization=org,
            local_send_id=send.pk,
            event_id=event.pk,
            recipient_user_id=recipient.pk,
            sender_user_id=owner.pk,
            sent_at=timezone.now(),
            due_at=timezone.now(),
            delivery_id=delivery_id,
            payload=payload,
            payload_hash=canonical_receipt_hash(payload),
        )
        with membership_fence(org.pk):
            deactivate_membership(org, recipient, run_id=None, generation=1)
        config = PromotionAdaptorConfig(
            enabled=True, base_url="http://127.0.0.1:9", api_key="synthetic-test-key"
        )
        bindings = PromotionSyncConfig(
            bindings=(
                OrgPromotionBinding(
                    org_id=org.pk, guild_id=int(GUILD), events={event.pk: 88}
                ),
            )
        )

        class NeverSend:
            def record(self, payload: dict[str, object]) -> None:
                raise AssertionError("Inactive member reached external client")

        with override_settings(PROMOTION_ADAPTOR=config, PROMOTION_SYNC=bindings):
            report = dispatch_due(client=NeverSend())
        row.refresh_from_db()
        self.assertEqual(report.leased, 0)
        self.assertEqual(row.state, OutboxState.PAUSED)
        self.assertEqual(row.last_reason, "member_inactive")
        self.assertIsNone(row.lease_token)
        self.assertIsNone(row.lease_expires_at)
        self.assertEqual(row.attempts, 0)
        self.assertEqual(row.payload, payload)
        self.assertTrue(PromoSend.objects.filter(pk=send.pk).exists())
        self.assertTrue(OrgUser.objects.filter(pk=member.pk).exists())
