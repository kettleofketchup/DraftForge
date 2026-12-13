from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from app.models import CustomUser
from common.game import GameType
from discordbot.services.member_names import MemberNames
from events.constants import Commitment
from events.eligibility.checks.requirements import check_event_requirements
from events.eligibility.context import EvalContext
from events.models import Event
from org.api_connections.orchestration import _member_count, _members
from org.api_tokens.sync import member_rows
from org.conduct.adapter import _is_member as conduct_member
from org.conduct.gate import get_conduct_settings
from org.conduct.leaderboard import conduct_board
from org.contributions.queries import leaderboard as contribution_board
from org.contributions.services import create_manual_award
from org.discord_names import apply_guild_member_names
from org.discord_sync.fence import membership_fence
from org.discord_sync.lifecycle import deactivate_membership
from org.features import FeatureKey, set_org_feature
from org.leadership.adapter import LEADERSHIP
from org.leadership.adapter import _is_member as leadership_member
from org.leadership.settings import get_leadership_settings
from org.membership import viewer_member_organization_ids
from org.mmr import set_org_mmr
from org.mmr_requests.views import _membership_or_400
from org.models import (
    ContributionEntry,
    Organization,
    OrgApiMmrPullTarget,
    OrgApiRunCheckpoint,
    OrgApiSyncRun,
    OrgMmrSyncState,
    OrgUser,
    OrgUserGameMmr,
)
from org.models_conduct import AttendanceOutcome, Outcome
from org.promotion.recipients import in_pool
from org.standing import ledger
from org.standing.periods import parse_period
from org.tests.test_api_connections_pull import PullBase, rows
from org.user_search import user_name_q
from org.views_profiles import _org_users


class ActiveReaderTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="readers_owner")
        self.org = Organization.objects.create(name="Active readers", owner=self.owner)
        self.user = CustomUser.objects.create(
            username="readers_member", discordId="900000000000000002"
        )
        self.other = CustomUser.objects.create(
            username="readers_active", discordId="900000000000000003"
        )
        self.member = OrgUser.objects.create(
            organization=self.org,
            user=self.user,
            guild_nickname="unique_departed_nickname",
        )
        self.active = OrgUser.objects.create(organization=self.org, user=self.other)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.event = Event.objects.create(
            name="Readers event",
            organization=self.org,
            created_by=self.owner,
            scheduled_at=timezone.now(),
            require_mmr_verified=True,
        )

    def depart(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            with membership_fence(self.org.pk):
                deactivate_membership(self.org, self.user, run_id=None, generation=0)

    def test_api_orchestration_snapshot_excludes_inactive(self) -> None:
        connection = self.org.api_connections.create(name="Readers snapshot")
        self.depart()
        self.assertEqual(_member_count(connection), 1)
        self.assertEqual(
            [row.org_user_id for row in _members(self.org.pk)], [self.active.pk]
        )

    def test_org_list_users_count_excludes_inactive(self) -> None:
        self.depart()
        response = self.client.get("/api/organizations/")
        self.assertEqual(response.status_code, 200)
        row = next(r for r in response.data if r["pk"] == self.org.pk)
        self.assertEqual(row["users_count"], 1)

    def test_org_member_list_excludes_inactive_after_cached_read(self) -> None:
        url = f"/api/organizations/{self.org.pk}/users/"
        before = self.client.get(url)
        self.assertEqual(before.status_code, 200)
        self.assertEqual(
            {r["orgUserPk"] for r in before.data}, {self.member.pk, self.active.pk}
        )
        self.depart()
        after = self.client.get(url)
        self.assertEqual({r["orgUserPk"] for r in after.data}, {self.active.pk})

    def test_org_user_search_excludes_inactive(self) -> None:
        OrgUser.objects.filter(pk=self.member.pk).update(is_active=False)
        self.assertFalse(
            CustomUser.objects.filter(
                user_name_q("unique_departed_nickname", org_id=self.org.pk)
            ).exists()
        )
        response = self.client.get(
            "/api/users/search/", {"q": "readers_member", "org_id": self.org.pk}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data[0]["membership"])

    def test_org_members_search_scope_excludes_departed(self) -> None:
        params = {"q": "readers_", "org_id": self.org.pk, "scope": "org_members"}
        before = self.client.get("/api/users/search/", params)
        self.assertEqual(before.status_code, 200)
        self.assertIn(self.user.pk, {row["pk"] for row in before.data})
        self.depart()
        after = self.client.get("/api/users/search/", params)
        self.assertEqual(after.status_code, 200)
        self.assertEqual({row["pk"] for row in after.data}, {self.other.pk})

    def test_current_user_snapshot_excludes_departed_org(self) -> None:
        self.depart()
        self.assertNotIn(self.org.pk, viewer_member_organization_ids(self.user))
        self.assertIn(self.org.pk, viewer_member_organization_ids(self.other))

    def test_event_eligibility_treats_inactive_as_nonmember(self) -> None:
        set_org_mmr(
            self.member,
            GameType.DOTA2,
            3000,
            mark_verified=True,
            verified_by=self.owner,
        )

        def context() -> EvalContext:
            return EvalContext.load(
                self.event, self.user, intent=Commitment.MAIN, now=timezone.now()
            )

        self.assertEqual(check_event_requirements(context()), [])
        self.depart()
        ctx = context()
        self.assertIsNone(ctx.org_user)
        self.assertTrue(check_event_requirements(ctx))

    def test_current_member_access_excludes_inactive(self) -> None:
        self.depart()
        for predicate in (conduct_member, leadership_member):
            with self.subTest(predicate=predicate.__module__):
                self.assertFalse(predicate(self.user, self.org.pk))
                self.assertTrue(predicate(self.other, self.org.pk))

    def test_history_detail_still_includes_inactive(self) -> None:
        self.depart()
        for feature, name in (
            (FeatureKey.CONTRIBUTIONS, "org-contributions-member"),
            (FeatureKey.CONDUCT, "org-conduct-member"),
            (FeatureKey.LEADERSHIP, "org-leadership-member"),
        ):
            with self.subTest(endpoint=name):
                set_org_feature(self.org, feature, enabled=True, actor=self.owner)
                response = self.client.get(
                    reverse(name, args=[self.org.pk, self.member.pk])
                )
                self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(OrgUser.objects.filter(pk=self.member.pk).exists())
        members = self.client.get(f"/api/organizations/{self.org.pk}/users/")
        self.assertNotIn(self.member.pk, {r["orgUserPk"] for r in members.data})
        ctx = EvalContext.load(
            self.event, self.user, intent=Commitment.MAIN, now=timezone.now()
        )
        self.assertIsNone(ctx.org_user)
        self.assertTrue(check_event_requirements(ctx))

    def test_contribution_conduct_leadership_lists_exclude_inactive(self) -> None:
        now = timezone.now()
        for member in (self.member, self.active):
            ledger.award(
                org=self.org, user=member.user, kind="manual", points=5, occurred_at=now
            )
            ledger.award(
                org=self.org,
                user=member.user,
                kind="captained",
                points=5,
                occurred_at=now,
            )
            AttendanceOutcome.objects.create(
                organization=self.org,
                org_user=member,
                event=self.event,
                event_name=self.event.name,
                event_starts_at=now,
                outcome=Outcome.ATTENDED,
                finalized_at=now,
            )
        self.depart()
        period = parse_period(self.org, "all")
        self.assertEqual(
            [r["org_user_pk"] for r in contribution_board(self.org, period)],
            [self.active.pk],
        )
        board = conduct_board(
            self.org, own=None, now=now, settings=get_conduct_settings(self.org)
        )
        self.assertEqual(
            {m.pk for m, _ in board.new} | {m.pk for m, _, _ in board.ranked},
            {self.active.pk},
        )
        leaders, _ = LEADERSHIP._points_rows(
            self.org, period, None, now=now, settings=get_leadership_settings(self.org)
        )
        self.assertEqual([r.org_user_id for r in leaders], [self.active.pk])
        self.assertEqual(
            ContributionEntry.objects.filter(org_user=self.member).count(), 2
        )
        self.assertTrue(AttendanceOutcome.objects.filter(org_user=self.member).exists())

    def test_departed_cannot_use_member_only_leadership(self) -> None:
        set_org_feature(self.org, FeatureKey.LEADERSHIP, enabled=True, actor=self.owner)
        self.client.force_authenticate(self.user)
        url = reverse("org-leadership-mine", args=[self.org.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.depart()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_current_profile_and_mmr_request_targets_exclude_inactive(self) -> None:
        self.depart()
        self.assertFalse(_org_users().filter(pk=self.member.pk).exists())
        with self.assertRaises(ValidationError):
            _membership_or_400(OrgUser, "org_user", self.member.pk)
        self.assertEqual(
            _membership_or_400(OrgUser, "org_user", self.active.pk).pk, self.active.pk
        )

    def test_manual_award_requires_current_membership(self) -> None:
        self.depart()
        with self.assertRaisesMessage(ValueError, "not a member"):
            create_manual_award(
                org=self.org,
                user=self.user,
                points=1,
                reason="manual",
                on_date=timezone.now().date(),
                actor=self.owner,
            )

    def test_name_sync_does_not_restore_departed_nickname(self) -> None:
        guild = "900000000000000001"
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=guild)
        self.depart()
        apply_guild_member_names(
            guild,
            [self.org.pk],
            [
                MemberNames(
                    discord_id=self.user.discordId,
                    username="member",
                    nick="new nickname",
                    global_name="Member",
                )
            ],
            complete=False,
        )
        self.member.refresh_from_db()
        self.assertIsNone(self.member.guild_nickname)

    def test_promotion_candidates_exclude_inactive(self) -> None:
        self.depart()
        with patch(
            "org.promotion.recipients.find_guild_joiner", return_value={"member": {}}
        ):
            self.assertFalse(in_pool(self.org, self.event, self.user))


class ActivePullReaderTests(PullBase):
    def test_api_mmr_member_rows_and_pull_skip_inactive(self) -> None:
        set_org_mmr(self.ou_alice, GameType.DOTA2, 1000, mark_verified=False)
        state = OrgMmrSyncState.objects.get(
            org_user=self.ou_alice, game_type=GameType.DOTA2
        )
        OrgUser.objects.filter(pk=self.ou_alice.pk).update(is_active=False)
        self.assertNotIn(
            self.alice.pk, {r["user_id"] for r in member_rows(self.org, GameType.DOTA2)}
        )
        run, _, _ = self.run_pull([rows((1001, 4000))])
        self.assertFalse(
            OrgApiMmrPullTarget.objects.filter(run=run, org_user=self.ou_alice).exists()
        )
        self.assertTrue(OrgMmrSyncState.objects.filter(pk=state.pk).exists())
        self.assertEqual(self.mmr(self.ou_alice), 1000)

    def test_pull_commit_skips_member_deactivated_after_snapshot(self) -> None:
        self.configure(overwrite_policy="replace", mark_verified=True)
        set_org_mmr(
            self.ou_alice,
            GameType.DOTA2,
            1000,
            mark_verified=True,
            verified_by=self.admin,
        )
        before = OrgUserGameMmr.objects.get(
            org_user=self.ou_alice, game_type=GameType.DOTA2
        )
        revision = OrgMmrSyncState.objects.get(
            org_user=self.ou_alice, game_type=GameType.DOTA2
        ).revision

        def depart_before_commit(run: OrgApiSyncRun, result: object) -> None:
            checkpoint = OrgApiRunCheckpoint.objects.get(run=run)
            if checkpoint.phase == "commit":
                OrgUser.objects.filter(pk=self.ou_alice.pk).update(is_active=False)

        run, _, _ = self.run_pull([rows((1001, 4000))], between=depart_before_commit)
        after = OrgUserGameMmr.objects.get(pk=before.pk)
        self.assertEqual(
            (after.mmr, after.verified_at, after.verified_by_id),
            (before.mmr, before.verified_at, before.verified_by_id),
        )
        self.assertEqual(
            OrgMmrSyncState.objects.get(
                org_user=self.ou_alice, game_type=GameType.DOTA2
            ).revision,
            revision,
        )
        target = OrgApiMmrPullTarget.objects.get(run=run, org_user=self.ou_alice)
        self.assertEqual(target.outcome_code, "skipped_inactive")
        self.assertIsNone(target.applied_revision)
        self.assertTrue(OrgApiRunCheckpoint.objects.filter(run=run).exists())
        self.assertEqual(run.state, OrgApiSyncRun.State.SUCCEEDED)
        self.assertEqual(run.skipped_policy_count, 1)
