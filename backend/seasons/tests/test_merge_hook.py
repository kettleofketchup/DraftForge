import itertools
from collections.abc import Callable

from django.test import TestCase

from app.models import CustomUser
from events.tests.actors import SYSTEM
from org.profile_merge import merge_profiles
from seasons.models import (
    Season,
    SeasonLog,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import LeftReason, MemberRole, TeamStatus
from seasons.tests.fixtures import (
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)
from user.discord_accounts import merge_discord_accounts

_discord_ids = itertools.count(915300)

Merge = Callable[[CustomUser, CustomUser], None]


def discord_merge(keep: CustomUser, drop: CustomUser) -> None:
    merge_discord_accounts(keep, drop)


def claim_merge(keep: CustomUser, drop: CustomUser) -> None:
    merge_profiles(keep, drop, actor=SYSTEM)


class MergeHookTests(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.season = make_season(self.league, status="registration_open")
        self.keep = make_org_member(self.org)
        self.drop = make_org_member(self.org)
        for user in (self.keep, self.drop):
            user.discordId = str(next(_discord_ids))
            user.save(update_fields=["discordId"])

    def _assert_drop_gone(self) -> None:
        self.assertFalse(CustomUser.objects.filter(pk=self.drop.pk).exists())
        self.assertFalse(SeasonTeamMember.objects.filter(user_id=self.drop.pk).exists())
        self.assertFalse(SeasonTeam.objects.filter(captain_id=self.drop.pk).exists())

    def _member(self, team: SeasonTeam, user: CustomUser) -> SeasonTeamMember:
        return SeasonTeamMember.objects.get(team=team, user=user)

    def test_discord_merge_users_on_different_teams_keep_wins(self) -> None:
        keep_team = make_team(self.season, self.keep)
        mate = make_org_member(self.org)
        drop_team = make_team(self.season, self.drop, [mate])
        drop_row = self._member(drop_team, self.drop)

        discord_merge(self.keep, self.drop)

        self._assert_drop_gone()
        drop_row.refresh_from_db()
        self.assertEqual(drop_row.user_id, self.keep.pk)
        self.assertFalse(drop_row.active)
        self.assertEqual(drop_row.left_reason, LeftReason.MERGED)
        drop_team.refresh_from_db()
        self.assertEqual(drop_team.captain_id, mate.pk)
        self.assertEqual(drop_team.status, TeamStatus.APPROVED)
        self.assertTrue(self._member(keep_team, self.keep).active)
        self.assertEqual(
            SeasonTeamMember.objects.filter(
                season=self.season, user=self.keep, active=True
            ).count(),
            1,
        )
        self.assertTrue(
            SeasonLog.objects.filter(
                season=self.season, action="identity_merged"
            ).exists()
        )

    def test_discord_merge_users_on_same_team(self) -> None:
        team = make_team(self.season, self.drop, [self.keep])

        discord_merge(self.keep, self.drop)

        self._assert_drop_gone()
        team.refresh_from_db()
        self.assertEqual(team.captain_id, self.keep.pk)
        rows = SeasonTeamMember.objects.filter(team=team, user=self.keep)
        self.assertEqual(rows.filter(active=True).count(), 1)
        self.assertEqual(
            rows.filter(active=False, left_reason=LeftReason.MERGED).count(), 1
        )

    def test_discord_merge_drop_captains_only_member_team_withdraws(self) -> None:
        make_team(self.season, self.keep)
        drop_team = make_team(self.season, self.drop)

        discord_merge(self.keep, self.drop)

        self._assert_drop_gone()
        drop_team.refresh_from_db()
        self.assertEqual(drop_team.status, TeamStatus.WITHDRAWN)
        self.assertIsNotNone(drop_team.withdrawn_at)
        self.assertEqual(drop_team.captain_id, self.keep.pk)

    def test_merge_drop_captain_with_only_substitutes_left(self) -> None:
        make_team(self.season, self.keep)
        sub = make_org_member(self.org)
        drop_team = make_team(self.season, self.drop)
        SeasonTeamMember.objects.create(team=drop_team, user=sub, role="substitute")

        discord_merge(self.keep, self.drop)

        self._assert_drop_gone()
        drop_team.refresh_from_db()
        self.assertEqual(drop_team.status, TeamStatus.APPROVED)
        self.assertEqual(drop_team.captain_id, sub.pk)
        sub_row = self._member(drop_team, sub)
        self.assertTrue(sub_row.active)
        self.assertEqual(sub_row.role, MemberRole.PLAYER)

    def _run_both(self, case: Callable[[Merge], None]) -> None:
        for merge in (discord_merge, claim_merge):
            with self.subTest(path=merge.__name__):
                self.setUp()
                case(merge)

    def test_merge_drop_inactive_row_where_keep_active(self) -> None:
        def case(merge: Merge) -> None:
            make_team(self.season, self.keep)
            other_captain = make_org_member(self.org)
            old = make_team(self.season, other_captain)
            row = SeasonTeamMember.objects.create(
                team=old, user=self.drop, active=False, left_reason="removed"
            )

            merge(self.keep, self.drop)

            self._assert_drop_gone()
            row.refresh_from_db()
            self.assertEqual(row.user_id, self.keep.pk)
            self.assertFalse(row.active)
            self.assertEqual(row.left_reason, "removed")

        self._run_both(case)

    def test_merge_drop_captains_withdrawn_team_where_keep_active(self) -> None:
        def case(merge: Merge) -> None:
            make_team(self.season, self.keep)
            withdrawn = make_team(self.season, self.drop, status="withdrawn")

            merge(self.keep, self.drop)

            self._assert_drop_gone()
            withdrawn.refresh_from_db()
            self.assertEqual(withdrawn.captain_id, self.keep.pk)
            self.assertEqual(withdrawn.status, TeamStatus.WITHDRAWN)
            self.assertEqual(
                SeasonTeamMember.objects.get(team=withdrawn).user_id, self.keep.pk
            )

        self._run_both(case)

    def test_profile_claim_stub_captain_and_player_succeeds(self) -> None:
        other_season = make_season(self.league, status="registration_open")
        captain_team = make_team(self.season, self.drop)
        other_captain = make_org_member(self.org)
        player_team = make_team(other_season, other_captain, [self.drop])
        captain_team.decided_by = self.drop
        captain_team.save(update_fields=["decided_by"])
        Season.objects.filter(pk=self.season.pk).update(created_by=self.drop)
        log = SeasonLog.objects.create(
            season=self.season, actor=self.drop, action="team_registered"
        )

        claim_merge(self.keep, self.drop)

        self._assert_drop_gone()
        captain_team.refresh_from_db()
        self.assertEqual(captain_team.captain_id, self.keep.pk)
        self.assertEqual(captain_team.decided_by_id, self.keep.pk)
        self.assertTrue(self._member(captain_team, self.keep).active)
        self.assertTrue(self._member(player_team, self.keep).active)
        self.season.refresh_from_db()
        self.assertEqual(self.season.created_by_id, self.keep.pk)
        log.refresh_from_db()
        self.assertEqual(log.actor_id, self.keep.pk)
