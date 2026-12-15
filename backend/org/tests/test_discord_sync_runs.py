from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from discordbot.membership_fetch import AccessProof, roster_digest
from discordbot.membership_schemas import DiscordMemberPayload
from discordbot.models import DiscordMembershipSource
from events.models import Event
from league.models import League
from org.discord_sync import checks, config, runs, sources
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipRunPage,
    OrgDiscordMembershipSync,
    OrgLog,
    OrgUser,
)

GUILD = "900000000000000070"
BOT = "900000000000000071"
MEMBER = "900000000000000072"


def payload(discord_id: str = MEMBER, *, bot: bool = False) -> DiscordMemberPayload:
    return DiscordMemberPayload(
        discord_id=discord_id, username=f"member_{discord_id}", nick="Nick", bot=bot
    )


class RunTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="run_owner")
        self.org = Organization.objects.create(
            name="Runs", owner=self.owner, discord_server_id=GUILD
        )
        self.sync = config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )
        self.source = sources.claim(
            GUILD, producer_label="tests", current_owner_token=None
        )
        self.now = timezone.now()

    def claim(self) -> runs.RunHandle:
        return runs.claim_due(now=self.now)[0]

    def ready(
        self, members: list[DiscordMemberPayload] | None = None
    ) -> runs.RunHandle:
        members = [payload()] if members is None else members
        handle = self.claim()
        if members:
            self.assertEqual(
                runs.stage_page(
                    handle.run_id,
                    lease_token=handle.lease_token,
                    page_index=0,
                    members=members,
                ),
                "stored",
            )
        self.assertEqual(
            runs.finalize(
                handle.run_id,
                lease_token=handle.lease_token,
                page_count=int(bool(members)),
                raw_count=len(members) + 1,
                human_count=sum(not m.bot for m in members),
                digest=roster_digest([m for m in members if not m.bot]),
                bot_id=BOT,
            ),
            "ready",
        )
        return handle

    def advance(self, handle: runs.RunHandle) -> runs.RunProgress:
        return runs.advance(handle.run_id, lease_token=handle.lease_token)

    def test_initial_reconcile_imports_humans_excludes_bots(self) -> None:
        h = self.ready([payload(), payload(BOT, bot=True)])
        self.advance(h)
        self.assertTrue(
            OrgUser.objects.filter(
                organization=self.org, user__discordId=MEMBER, is_active=True
            ).exists()
        )
        self.assertFalse(CustomUser.objects.filter(discordId=BOT).exists())

    def test_rejected_absence_proof_cannot_finish_repair(self) -> None:
        user = CustomUser.objects.create(username="proof_candidate", discordId=MEMBER)
        OrgUser.objects.create(organization=self.org, user=user)
        h = self.ready([])
        self.advance(h)
        check = checks.claim(scope="run", run_id=h.run_id, now=self.now)[0]
        self.assertEqual(
            checks.apply_results(
                [checks.CheckResult(token=check.token, state="absent")], now=self.now
            ).stale,
            1,
        )
        self.assertFalse(self.advance(h).complete)
        runs.finish(h.run_id, lease_token=h.lease_token)
        self.sync.refresh_from_db()
        self.assertIsNone(self.sync.last_success_at)
        self.assertEqual(self.sync.current_run_id, h.run_id)

    def test_staging_alone_has_no_effect(self) -> None:
        h = self.claim()
        runs.stage_page(
            h.run_id, lease_token=h.lease_token, page_index=0, members=[payload()]
        )
        self.assertFalse(CustomUser.objects.filter(discordId=MEMBER).exists())

    def test_identical_page_retry_ok_conflicting_aborts(self) -> None:
        h = self.claim()
        for expected in ["stored", "identical"]:
            self.assertEqual(
                runs.stage_page(
                    h.run_id,
                    lease_token=h.lease_token,
                    page_index=0,
                    members=[payload()],
                ),
                expected,
            )
        self.assertEqual(
            runs.stage_page(
                h.run_id, lease_token=h.lease_token, page_index=0, members=[]
            ),
            "aborted",
        )
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).error_code,
            "invalid_roster",
        )

    def test_finalize_rejects_count_digest_mismatch(self) -> None:
        for change in [
            {"page_count": 2},
            {"human_count": 4},
            {"digest": "bad"},
            {"raw_count": 0},
            {"bot_id": "invalid"},
        ]:
            with self.subTest(change=change):
                self.sync.refresh_from_db()
                self.sync.next_reconcile_at = self.now
                self.sync.save()
                h = self.claim()
                runs.stage_page(
                    h.run_id,
                    lease_token=h.lease_token,
                    page_index=0,
                    members=[payload()],
                )
                args = dict(
                    page_count=1,
                    raw_count=2,
                    human_count=1,
                    digest=roster_digest([payload()]),
                    bot_id=BOT,
                )
                args.update(change)
                self.assertEqual(
                    runs.finalize(h.run_id, lease_token=h.lease_token, **args),
                    "invalid",
                )

    def test_zero_humans_valid_with_bot_proof(self) -> None:
        h = self.ready([])
        self.advance(h)
        self.advance(h)
        runs.finish(h.run_id, lease_token=h.lease_token)
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "completed"
        )

    def test_absent_from_roster_becomes_candidate_not_removal(self) -> None:
        user = CustomUser.objects.create(username="missing", discordId=MEMBER)
        member = OrgUser.objects.create(organization=self.org, user=user)
        h = self.ready([])
        self.advance(h)
        self.assertTrue(
            OrgDiscordMembershipCheck.objects.filter(
                run_id=h.run_id, user=user, origin="run"
            ).exists()
        )
        member.refresh_from_db()
        self.assertTrue(member.is_active)

    def test_no_two_current_runs_per_org(self) -> None:
        h = self.claim()
        self.assertEqual(runs.claim_due(now=self.now), [])
        self.sync.refresh_from_db()
        self.assertEqual(self.sync.current_run_id, h.run_id)

    def test_expired_run_swept_and_rescheduled(self) -> None:
        h = self.claim()
        runs.sweep(self.now + timedelta(minutes=11))
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "expired"
        )
        self.sync.refresh_from_db()
        self.assertIsNone(self.sync.current_run_id)
        self.assertIsNotNone(self.sync.next_reconcile_at)

    def test_staging_cleanup_after_1h(self) -> None:
        h = self.ready([])
        OrgDiscordMembershipRunPage.objects.create(
            run_id=h.run_id, page_index=1, digest="old"
        )
        OrgDiscordMembershipRun.objects.filter(pk=h.run_id).update(
            state="completed", completed_at=self.now - timedelta(hours=2)
        )
        runs.sweep(self.now)
        self.assertFalse(
            OrgDiscordMembershipRunPage.objects.filter(run_id=h.run_id).exists()
        )

    def test_summary_derived_not_caller_supplied(self) -> None:
        h = self.ready()
        self.advance(h)
        self.advance(h)
        self.advance(h)
        runs.finish(h.run_id, lease_token=h.lease_token)
        self.sync.refresh_from_db()
        self.assertEqual(self.sync.last_summary["added"], 1)
        self.assertEqual(sum(self.sync.last_summary.values()), 1)

    def test_backoff_progression(self) -> None:
        for index in range(8):
            h = self.claim()
            with patch("org.discord_sync.runs.timezone.now", return_value=self.now):
                runs.fail(
                    h.run_id, lease_token=h.lease_token, error_code="fetch_failed"
                )
            self.sync.refresh_from_db()
            self.assertEqual(
                self.sync.next_reconcile_at,
                self.now + timedelta(seconds=min(30 * 2**index, 900)),
            )
            self.now = self.sync.next_reconcile_at
            DiscordMembershipSource.objects.filter(guild_id=GUILD).update(
                available_until=self.now + timedelta(minutes=5),
                owner_lease_expires_at=self.now + timedelta(minutes=5),
            )

    def test_failure_log_only_on_transition(self) -> None:
        for _ in range(2):
            h = self.claim()
            with patch("org.discord_sync.runs.timezone.now", return_value=self.now):
                runs.fail(
                    h.run_id, lease_token=h.lease_token, error_code="fetch_failed"
                )
            self.sync.refresh_from_db()
            self.now = self.sync.next_reconcile_at
        self.assertEqual(
            OrgLog.objects.filter(
                organization=self.org, action="discord_sync_failed"
            ).count(),
            1,
        )

    def test_old_owner_renew_release_rejected(self) -> None:
        h = self.claim()
        self.assertTrue(runs.release(h.run_id, lease_token=h.lease_token))
        newer = self.claim()
        self.assertEqual(h.run_id, newer.run_id)
        self.assertNotEqual(h.lease_token, newer.lease_token)
        self.assertIsNone(runs.renew(h.run_id, lease_token=h.lease_token, now=self.now))
        self.assertFalse(runs.release(h.run_id, lease_token=h.lease_token))

    def test_partial_staging_reclaim_refetches(self) -> None:
        h = self.claim()
        runs.stage_page(
            h.run_id, lease_token=h.lease_token, page_index=0, members=[payload()]
        )
        runs.release(h.run_id, lease_token=h.lease_token)
        newer = self.claim()
        self.assertEqual(newer.phase, "claimed")
        self.assertFalse(
            OrgDiscordMembershipRunPage.objects.filter(run_id=h.run_id).exists()
        )

    def test_dispatcher_pause_resume_same_run(self) -> None:
        h = self.ready()
        self.advance(h)
        runs.release(h.run_id, lease_token=h.lease_token)
        newer = self.claim()
        self.assertEqual(newer.run_id, h.run_id)
        self.assertEqual(newer.phase_cursor, 1)
        self.advance(newer)
        self.advance(newer)
        runs.finish(h.run_id, lease_token=newer.lease_token)
        self.sync.refresh_from_db()
        self.assertEqual(self.sync.last_summary["added"], 1)

    def test_reclaim_revalidates_generation_epoch_revision(self) -> None:
        h = self.ready()
        runs.release(h.run_id, lease_token=h.lease_token)
        DiscordMembershipSource.objects.filter(guild_id=GUILD).update(
            observation_revision=99
        )
        handles = runs.claim_due(now=self.now)
        self.assertNotIn(h.run_id, [handle.run_id for handle in handles])
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "stale"
        )

    def test_fetch_renews_lease(self) -> None:
        h = self.claim()
        expiry = runs.renew(
            h.run_id, lease_token=h.lease_token, now=self.now + timedelta(seconds=20)
        )
        self.assertEqual(expiry, self.now + timedelta(seconds=110))

    def test_expired_lease_resumes_applying_cursor(self) -> None:
        members = [payload(str(900000000000002000 + i)) for i in range(101)]
        h = self.ready(members)
        self.advance(h)
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).phase_cursor, 100
        )
        later = self.now + timedelta(seconds=100)
        DiscordMembershipSource.objects.filter(guild_id=GUILD).update(
            available_until=later + timedelta(minutes=5),
            owner_lease_expires_at=later + timedelta(minutes=5),
        )
        newer = runs.claim_due(now=later)[0]
        self.assertEqual((newer.run_id, newer.phase_cursor), (h.run_id, 100))
        with patch("org.discord_sync.runs.timezone.now", return_value=later):
            self.advance(newer)
            self.advance(newer)
            runs.finish(h.run_id, lease_token=newer.lease_token)
        self.sync.refresh_from_db()
        self.assertEqual(self.sync.last_summary["added"], 101)

    def test_finalize_rejects_duplicates_across_pages(self) -> None:
        h = self.claim()
        for index in range(2):
            runs.stage_page(
                h.run_id,
                lease_token=h.lease_token,
                page_index=index,
                members=[payload()],
            )
        self.assertEqual(
            runs.finalize(
                h.run_id,
                lease_token=h.lease_token,
                page_count=2,
                raw_count=3,
                human_count=2,
                digest=roster_digest([payload(), payload()]),
                bot_id=BOT,
            ),
            "invalid",
        )

    def test_stale_source_run_pages_are_cleaned_without_completed_timestamp(
        self,
    ) -> None:
        h = self.claim()
        runs.stage_page(
            h.run_id, lease_token=h.lease_token, page_index=0, members=[payload()]
        )
        sources.heartbeat(
            GUILD,
            epoch=self.source.epoch,
            owner_token=self.source.owner_token,
            available=False,
        )
        runs.sweep(self.now + timedelta(hours=2))
        self.assertFalse(
            OrgDiscordMembershipRunPage.objects.filter(run_id=h.run_id).exists()
        )

    def test_reclaim_revalidates_generation(self) -> None:
        h = self.ready()
        runs.release(h.run_id, lease_token=h.lease_token)
        OrgDiscordMembershipSync.objects.filter(pk=self.sync.pk).update(generation=2)
        self.assertNotIn(
            h.run_id, [handle.run_id for handle in runs.claim_due(now=self.now)]
        )
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "stale"
        )

    def test_reclaim_revalidates_source_epoch(self) -> None:
        h = self.ready()
        runs.release(h.run_id, lease_token=h.lease_token)
        sources.claim(
            GUILD,
            producer_label="replacement",
            current_owner_token=self.source.owner_token,
        )
        self.assertNotIn(
            h.run_id, [handle.run_id for handle in runs.claim_due(now=timezone.now())]
        )
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "stale"
        )

    def test_reclaim_revalidates_snapshot_expiry(self) -> None:
        h = self.ready()
        runs.release(h.run_id, lease_token=h.lease_token)
        later = self.now + timedelta(minutes=11)
        DiscordMembershipSource.objects.filter(guild_id=GUILD).update(
            available_until=later + timedelta(minutes=5),
            owner_lease_expires_at=later + timedelta(minutes=5),
        )
        self.assertNotIn(
            h.run_id, [handle.run_id for handle in runs.claim_due(now=later)]
        )
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "expired"
        )

    def test_candidates_include_role_only_holders_of_this_org_only(self) -> None:
        other = Organization.objects.create(name="Other", owner=self.owner)
        league = League.objects.create(name="Child", organization=self.org)
        other_league = League.objects.create(name="Other child", organization=other)
        event = Event.objects.create(
            name="Hosted", organization=self.org, scheduled_at=self.now
        )
        role_users = [
            CustomUser.objects.create(
                username=f"role_{i}", discordId=str(900000000000000080 + i)
            )
            for i in range(7)
        ]
        self.org.staff.add(role_users[0])
        self.org.promoters.add(role_users[1])
        league.admins.add(role_users[2])
        league.staff.add(role_users[3])
        event.host = role_users[4]
        event.save(update_fields=["host"])
        event.helpers.add(role_users[5])
        other_league.staff.add(role_users[6])
        self.org.staff.add(role_users[2])
        h = self.ready([])
        self.advance(h)
        self.assertEqual(
            set(
                OrgDiscordMembershipCheck.objects.filter(run_id=h.run_id).values_list(
                    "user_id", flat=True
                )
            ),
            {user.pk for user in role_users[:6]},
        )

    def test_candidate_creation_is_bounded(self) -> None:
        users = [
            CustomUser.objects.create(
                username=f"bounded_{i}", discordId=str(900000000000001000 + i)
            )
            for i in range(101)
        ]
        self.org.staff.add(*users)
        h = self.ready([])
        self.advance(h)
        self.assertEqual(
            OrgDiscordMembershipCheck.objects.filter(run_id=h.run_id).count(), 100
        )
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "applying"
        )
        self.advance(h)
        self.assertEqual(
            OrgDiscordMembershipCheck.objects.filter(run_id=h.run_id).count(), 101
        )
        self.assertEqual(
            OrgDiscordMembershipRun.objects.get(pk=h.run_id).state, "checking"
        )

    def test_checking_resume_invalidates_old_tokens_without_duplicate_summary(
        self,
    ) -> None:
        user = CustomUser.objects.create(username="resume_absent", discordId=MEMBER)
        OrgUser.objects.create(organization=self.org, user=user)
        h = self.ready([])
        self.advance(h)
        old = checks.claim(scope="run", run_id=h.run_id, now=self.now)[0]
        runs.release(h.run_id, lease_token=h.lease_token)
        newer = self.claim()
        self.assertEqual(newer.phase, "checking")
        stale = checks.CheckResult(
            token=old.token,
            state="absent",
            access_proof=AccessProof(BOT, GUILD, self.now),
        )
        self.assertEqual(checks.apply_results([stale], now=self.now).stale, 1)
        self.now = timezone.now()
        fresh = checks.claim(scope="run", run_id=h.run_id, now=self.now)[0]
        self.assertEqual(
            checks.apply_results(
                [
                    checks.CheckResult(
                        token=fresh.token,
                        state="absent",
                        access_proof=AccessProof(BOT, GUILD, self.now),
                    )
                ],
                now=self.now,
            ).applied,
            1,
        )
        runs.finish(h.run_id, lease_token=newer.lease_token)
        self.sync.refresh_from_db()
        self.assertEqual(self.sync.last_summary["deactivated"], 1)

    def test_claim_one_guild_at_a_time(self) -> None:
        other = Organization.objects.create(
            name="Other guild", owner=self.owner, discord_server_id=BOT
        )
        config.set_enabled(other, enabled=True, expected_generation=0, actor=self.owner)
        sources.claim(BOT, producer_label="tests", current_owner_token=None)
        self.assertEqual({h.guild_id for h in runs.claim_due(now=self.now)}, {GUILD})
