from datetime import UTC, datetime, timedelta
from typing import Any

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from discordbot.membership_fetch import AccessProof
from discordbot.models import DiscordMembershipSource
from org.discord_sync import checks, config, runs, sources
from org.discord_sync.gates import request_member_check
from org.models import Organization, OrgUser
from org.tests.test_discord_sync_runs import BOT, GUILD, MEMBER, payload


class CheckTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="check_owner")
        self.user = CustomUser.objects.create(username="check_member", discordId=MEMBER)
        self.org = Organization.objects.create(
            name="Checks", owner=self.owner, discord_server_id=GUILD
        )
        self.member = OrgUser.objects.create(organization=self.org, user=self.user)
        self.sync = config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )
        self.source = sources.claim(
            GUILD, producer_label="tests", current_owner_token=None
        )
        self.now = timezone.now()

    def claim(self, origin: str = "hint") -> checks.CheckHandle:
        request_member_check(self.org, self.user, origin=origin)
        return checks.claim(scope="pending", run_id=None, now=self.now)[0]

    def result(
        self, h: checks.CheckHandle, state: str = "absent", **kwargs: Any
    ) -> checks.ApplyCounts:
        defaults = dict(
            member=payload() if state == "present" else None,
            access_proof=AccessProof(BOT, GUILD, self.now),
            reason="fetch_failed" if state == "unavailable" else None,
        )
        defaults.update(kwargs)
        return checks.apply_results(
            [checks.CheckResult(token=h.token, state=state, **defaults)], now=self.now
        )

    def test_absent_deactivates_and_revokes_staff(self) -> None:
        self.org.staff.add(self.user)
        self.assertEqual(self.result(self.claim()).applied, 1)
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_active)
        self.assertFalse(self.org.staff.filter(pk=self.user.pk).exists())

    def test_unavailable_result_never_deactivates(self) -> None:
        self.assertEqual(self.result(self.claim(), "unavailable").failed, 1)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)
        self.sync.refresh_from_db()
        self.assertEqual(
            (self.sync.state, self.sync.reason), ("degraded", "fetch_failed")
        )

    def test_absent_for_protected_counts_protected(self) -> None:
        self.org.admins.add(self.user)
        self.assertEqual(self.result(self.claim()).protected, 1)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_absent_role_only_creates_tombstone(self) -> None:
        self.member.delete()
        self.org.promoters.add(self.user)
        self.assertEqual(self.result(self.claim()).applied, 1)
        self.assertFalse(
            OrgUser.objects.get(organization=self.org, user=self.user).is_active
        )
        self.assertFalse(self.org.promoters.exists())

    def test_present_reactivates_same_pk(self) -> None:
        OrgUser.objects.filter(pk=self.member.pk).update(is_active=False)
        self.assertEqual(self.result(self.claim(), "present").applied, 1)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)
        self.assertEqual(
            OrgUser.objects.get(organization=self.org, user=self.user).pk,
            self.member.pk,
        )

    def test_stale_revision_rejected(self) -> None:
        h = self.claim()
        sources.record_hint(
            GUILD,
            epoch=self.source.epoch,
            owner_token=self.source.owner_token,
            discord_id=MEMBER,
            delivery_id="newer",
        )
        self.assertEqual(self.result(h).stale, 1)

    def test_generation_aba_rejects_old_results(self) -> None:
        h = self.claim()
        config.set_linked_guild(self.org, guild_id=BOT)
        config.set_linked_guild(self.org, guild_id=GUILD)
        self.assertEqual(self.result(h).stale, 1)

    def test_actual_org_guild_checked_uncached(self) -> None:
        h = self.claim()
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=BOT)
        self.assertEqual(self.result(h).stale, 1)

    def test_disable_mid_batch_rejects(self) -> None:
        h = self.claim()
        config.set_enabled(
            self.org, enabled=False, expected_generation=1, actor=self.owner
        )
        self.assertEqual(self.result(h).stale, 1)

    def test_source_retired_mid_batch_rejects(self) -> None:
        h = self.claim()
        sources.heartbeat(
            GUILD,
            epoch=self.source.epoch,
            owner_token=self.source.owner_token,
            available=False,
        )
        self.assertEqual(self.result(h).stale, 1)

    def test_identity_relink_rejected(self) -> None:
        h = self.claim()
        CustomUser.objects.filter(pk=self.user.pk).update(discordId=BOT)
        self.assertEqual(self.result(h).stale, 1)

    def test_expired_token_rejected(self) -> None:
        h = self.claim()
        self.now += timedelta(seconds=31)
        self.assertEqual(self.result(h).stale, 1)

    def test_result_replay_idempotent(self) -> None:
        h = self.claim()
        self.assertEqual(self.result(h).applied, 1)
        self.assertEqual(self.result(h).unchanged, 1)

    def test_absent_requires_fresh_access_proof(self) -> None:
        for proof in [
            None,
            AccessProof(BOT, "900000000000000099", self.now),
            AccessProof("bad", GUILD, self.now),
            AccessProof(BOT, GUILD, self.now - timedelta(seconds=1)),
        ]:
            with self.subTest(proof=proof):
                self.assertEqual(self.result(self.claim(), access_proof=proof).stale, 1)
                self.member.refresh_from_db()
                self.assertTrue(self.member.is_active)

    def test_hint_absent_applied_with_fresh_proof(self) -> None:
        self.assertEqual(self.result(self.claim()).applied, 1)

    def test_hint_absent_without_proof_not_applied(self) -> None:
        self.assertEqual(self.result(self.claim(), access_proof=None).stale, 1)

    def test_monotonic_or_skewed_proof_rejected(self) -> None:
        for checked_at in [
            123.0,
            datetime.now(),
            self.now + timedelta(seconds=1),
            datetime(2020, 1, 1, tzinfo=UTC),
        ]:
            with self.subTest(checked_at=checked_at):
                self.assertEqual(
                    self.result(
                        self.claim(), access_proof=AccessProof(BOT, GUILD, checked_at)
                    ).stale,
                    1,
                )

    def test_pending_grant_check_survives_unrelated_hint(self) -> None:
        request_member_check(self.org, self.user, origin="grant")
        sources.record_hint(
            GUILD,
            epoch=self.source.epoch,
            owner_token=self.source.owner_token,
            discord_id=BOT,
            delivery_id="unrelated",
        )
        h = next(
            h
            for h in checks.claim(scope="pending", run_id=None, now=self.now)
            if h.discord_id == MEMBER
        )
        self.assertEqual(self.result(h).applied, 1)

    def test_check_baseline_stamped_at_claim(self) -> None:
        check = request_member_check(self.org, self.user, origin="hint")
        self.assertIsNone(check.source_epoch)
        self.assertIsNone(check.baseline_revision)
        h = checks.claim(scope="pending", run_id=None, now=self.now)[0]
        check.refresh_from_db()
        self.assertEqual(check.baseline_revision, h.baseline_revision)
        self.assertEqual(check.source_epoch, self.source.epoch)
        self.assertEqual(check.claimed_at, self.now)
        self.assertEqual(h.expires_at, self.now + timedelta(seconds=30))
        self.assertNotEqual(check.token_hash, h.token)

    def test_pending_hint_binds_replacement_epoch_then_rejects_retirement(self) -> None:
        check = request_member_check(self.org, self.user, origin="hint")
        sources.heartbeat(
            GUILD,
            epoch=self.source.epoch,
            owner_token=self.source.owner_token,
            available=False,
        )
        self.assertEqual(checks.claim(scope="pending", run_id=None, now=self.now), [])
        replacement = sources.claim(
            GUILD,
            producer_label="replacement",
            current_owner_token=self.source.owner_token,
        )
        self.now = timezone.now()
        h = checks.claim(scope="pending", run_id=None, now=self.now)[0]
        check.refresh_from_db()
        self.assertEqual(check.source_epoch, replacement.epoch)
        self.assertEqual(
            check.baseline_revision,
            DiscordMembershipSource.objects.get(guild_id=GUILD).observation_revision,
        )
        sources.heartbeat(
            GUILD,
            epoch=replacement.epoch,
            owner_token=replacement.owner_token,
            available=False,
        )
        self.assertEqual(self.result(h).stale, 1)

    def test_present_mismatched_member_rejected(self) -> None:
        self.assertEqual(
            self.result(self.claim(), "present", member=payload(BOT)).stale, 1
        )

    def test_stale_observation_is_requeued_with_fresh_baseline(self) -> None:
        h = self.claim()
        sources.record_hint(
            GUILD,
            epoch=self.source.epoch,
            owner_token=self.source.owner_token,
            discord_id=BOT,
            delivery_id="other_member",
        )
        self.assertEqual(self.result(h).stale, 1)
        runs.sweep(self.now)
        self.now += timedelta(seconds=31)
        fresh = next(
            h
            for h in checks.claim(scope="pending", run_id=None, now=self.now)
            if h.discord_id == MEMBER
        )
        self.assertEqual(self.result(fresh).applied, 1)

    def test_userless_present_resolves_identity(self) -> None:
        request_member_check(self.org, None, origin="hint", discord_id=BOT)
        h = checks.claim(scope="pending", run_id=None, now=self.now)[0]
        self.assertEqual(self.result(h, "present", member=payload(BOT)).applied, 1)
        self.assertTrue(
            OrgUser.objects.filter(
                organization=self.org, user__discordId=BOT, is_active=True
            ).exists()
        )
