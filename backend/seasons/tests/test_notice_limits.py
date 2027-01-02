from datetime import timedelta

from app.models import CustomUser
from seasons.models import Season, SeasonNotice, SeasonTeam, SeasonTeamMember
from seasons.notices.schemas import NoticeFacts
from seasons.tests.fixtures import make_notice, make_org_member, make_season, make_team
from seasons.tests.test_notice_plan import NoticeCase

ADDED = "season.roster_added"
REMOVED = "season.roster_removed"


class RosterCapTests(NoticeCase):
    def setUp(self) -> None:
        self.player = make_org_member(self.org)

    def row(self, user: CustomUser, team: SeasonTeam, *, active: bool) -> int:
        return SeasonTeamMember.objects.create(
            team=team,
            user=user,
            active=active,
            left_reason="" if active else "removed",
        ).pk

    def change(
        self,
        key: str,
        *,
        user: CustomUser | None = None,
        team: SeasonTeam | None = None,
        active: bool | None = None,
        as_admin: bool = False,
    ) -> SeasonNotice:
        """A roster notice whose fact holds, unless ``active`` says otherwise."""
        holds = key == ADDED if active is None else active
        member_id = self.row(user or self.player, team or self.a, active=holds)
        facts = NoticeFacts(
            member_id=member_id,
            actor_id=(self.staff if as_admin else self.cap_a).pk,
            as_admin=as_admin,
        )
        return make_notice(self.season, key, facts, now=self.now)

    def outcome(self, notice: SeasonNotice) -> str:
        plan = self.plan(notice)
        return plan.reason or plan.action

    def test_fourth_added_message_is_dropped_but_a_removed_one_is_not(self) -> None:
        for _ in range(3):
            self.change(ADDED, active=False)
        fourth = self.change(ADDED)
        self.assertEqual(self.outcome(fourth), "rate_limited")
        SeasonTeamMember.objects.filter(user=self.player).update(
            active=False, left_reason="removed"
        )
        self.assertEqual(self.outcome(self.change(REMOVED)), "send")

    def test_player_cap_counts_admin_changes_too(self) -> None:
        for _ in range(3):
            self.change(ADDED, active=False, as_admin=True)
        self.assertEqual(
            self.outcome(self.change(ADDED, as_admin=True)), "rate_limited"
        )

    def test_old_notices_and_other_players_do_not_count(self) -> None:
        other = make_org_member(self.org)
        for _ in range(3):
            self.change(ADDED, user=other, active=False)
        old = [self.change(ADDED, active=False).pk for _ in range(3)]
        SeasonNotice.objects.filter(pk__in=old).update(
            created_at=self.now - timedelta(hours=25)
        )
        self.assertEqual(self.outcome(self.change(ADDED)), "send")

    def test_result_does_not_depend_on_the_planning_order(self) -> None:
        for descending in (False, True):
            with self.subTest(descending=descending):
                SeasonNotice.objects.all().delete()
                user = make_org_member(self.org)
                # The first addition was undone; later rows share the live one.
                undone = self.change(ADDED, user=user, active=False)
                live = self.row(user, self.a, active=True)
                facts = NoticeFacts(
                    member_id=live, actor_id=self.cap_a.pk, as_admin=False
                )
                notices = [
                    undone,
                    *(
                        make_notice(self.season, ADDED, facts, now=self.now)
                        for _ in range(3)
                    ),
                ]
                ordered = notices[::-1] if descending else notices
                results = {n.pk: self.outcome(n) for n in ordered}
                self.assertEqual(
                    [results[n.pk] for n in notices],
                    ["fact_changed", "send", "send", "rate_limited"],
                )

    def test_captain_cap_covers_both_messages_and_all_teams(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(roster_max=5)
        second = make_team(self.season, make_org_member(self.org))
        for n in range(9):
            self.change(
                (ADDED, REMOVED)[n % 2],
                user=make_org_member(self.org),
                team=(self.a, second)[n % 2],
            )
        tenth = self.change(ADDED, user=make_org_member(self.org))
        eleventh = self.change(REMOVED, user=make_org_member(self.org), team=second)
        self.assertEqual(self.outcome(eleventh), "rate_limited")
        self.assertEqual(self.outcome(tenth), "send")

        by_admin = self.change(ADDED, user=make_org_member(self.org), as_admin=True)
        self.assertEqual(self.outcome(by_admin), "send")

    def test_admin_changes_do_not_use_up_the_captain_cap(self) -> None:
        for _ in range(2 * self.season.roster_max):
            notice = self.change(ADDED, user=make_org_member(self.org), as_admin=True)
            facts = {**notice.facts, "actor_id": self.cap_a.pk}
            SeasonNotice.objects.filter(pk=notice.pk).update(facts=facts)
        self.assertEqual(self.outcome(self.change(ADDED)), "send")

    def test_captain_cap_is_per_season(self) -> None:
        other = make_season(self.league)
        for n in range(2 * self.season.roster_max):
            facts = NoticeFacts(member_id=n, actor_id=self.cap_a.pk, as_admin=False)
            make_notice(other, ADDED, facts, now=self.now)
        self.assertEqual(self.outcome(self.change(ADDED)), "send")
