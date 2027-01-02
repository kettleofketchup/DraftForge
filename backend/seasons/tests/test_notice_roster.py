from datetime import timedelta
from typing import Any
from unittest import mock

from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from app.models import CustomUser
from discordbot.tests.ledger_bridge import ledger_bridge
from notifications.models import group_scope
from notifications.policy import set_preference
from org.models import OrgUser
from seasons.api_schemas import MemberRefWithRole, TeamRegistration
from seasons.models import (
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonNotice,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.notices.plan import plan_notice
from seasons.notices.render import MUTE_FOOTER
from seasons.notices.schemas import NoticeFacts, PlanOut
from seasons.services.registration import add_member, register_team, remove_member
from seasons.services.reschedule import respond, staff_set_time
from seasons.tasks import deliver_season_notice
from seasons.tests.fixtures import make_org_member
from seasons.tests.test_notice_emit import EmitCase
from user.discord_accounts import merge_discord_accounts

ADDED = "season.roster_added"
REMOVED = "season.roster_removed"
DECLINED = "season.reschedule_declined"


def ref(user: CustomUser) -> MemberRefWithRole:
    return MemberRefWithRole(discord_username=user.username)


class RosterCase(EmitCase):
    def setUp(self) -> None:
        super().setUp()
        self.season, self.team = self.registration()
        assert self.team.captain is not None
        self.captain: CustomUser = self.team.captain
        self.player = make_org_member(self.org)

    def add(
        self, user: CustomUser | None = None, *, by: CustomUser | None = None
    ) -> SeasonTeamMember:
        return add_member(
            self.team,
            by or self.captain,
            ref(user or self.player),
            "player",
            as_admin=by is not None,
        )

    def remove(self, member: SeasonTeamMember, *, by: CustomUser | None = None) -> None:
        remove_member(self.team, by or self.captain, member, as_admin=by == self.admin)

    def notice(self, key: str, member: SeasonTeamMember) -> SeasonNotice:
        return SeasonNotice.objects.get(key=f"{key}:{member.pk}")

    def assert_sent_to(self, notice: SeasonNotice, user: CustomUser) -> PlanOut:
        plan = plan_notice(notice.pk)
        self.assertEqual(plan.action, "send", plan.reason)
        assert plan.dm is not None
        self.assertEqual(plan.dm.user_ids, [user.pk])
        return plan

    def assert_dropped(self, notice: SeasonNotice, reason: str) -> None:
        plan = plan_notice(notice.pk)
        self.assertEqual((plan.action, plan.reason), ("drop", reason))


class RosterEmitTests(RosterCase):
    def test_registration_tells_everyone_but_the_captain(self) -> None:
        captain, *players = (make_org_member(self.org) for _ in range(4))
        data = TeamRegistration(name="Storm", members=[ref(p) for p in players])
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            team = register_team(self.season, captain, data)
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(self.publish.call_count, 3)
        rows = {
            m.pk: m.user_id for m in SeasonTeamMember.objects.filter(team=team).all()
        }
        notices = list(SeasonNotice.objects.order_by("pk"))
        self.assertEqual({n.message_key for n in notices}, {ADDED})
        facts = [NoticeFacts.model_validate(n.facts) for n in notices]
        self.assertEqual([rows[f.member_id] for f in facts], [p.pk for p in players])
        self.assertEqual(
            {(f.actor_id, f.as_admin) for f in facts}, {(captain.pk, False)}
        )

    def test_adding_records_the_actor(self) -> None:
        for by, as_admin in ((None, False), (self.admin, True)):
            with self.subTest(as_admin=as_admin):
                user = make_org_member(self.org)
                member = self.add(user, by=by)
                notice = self.notice(ADDED, member)
                self.assertEqual(
                    NoticeFacts.model_validate(notice.facts),
                    NoticeFacts(
                        member_id=member.pk,
                        actor_id=(by or self.captain).pk,
                        as_admin=as_admin,
                    ),
                )
                self.assert_sent_to(notice, user)

    def test_refused_player_gets_nothing(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(player_mmr_cap=1000)
        strong = make_org_member(self.org, mmr=5000)
        with self.assertRaises(ValidationError):
            self.add(strong)
        with self.assertRaises(ValidationError):
            register_team(
                self.season,
                make_org_member(self.org),
                TeamRegistration(name="Storm", members=[ref(strong)]),
            )
        self.assertFalse(SeasonNotice.objects.exists())

    def test_removal_is_told_but_leaving_is_not(self) -> None:
        for by, as_admin in ((None, False), (self.admin, True)):
            with self.subTest(as_admin=as_admin):
                user = make_org_member(self.org)
                member = self.add(user)
                self.remove(member, by=by)
                notice = self.notice(REMOVED, member)
                self.assertEqual(
                    NoticeFacts.model_validate(notice.facts),
                    NoticeFacts(
                        member_id=member.pk,
                        actor_id=(by or self.captain).pk,
                        as_admin=as_admin,
                    ),
                )
                self.assert_sent_to(notice, user)

        leaver = self.add(self.player)
        self.remove(leaver, by=self.player)
        self.assertFalse(
            SeasonNotice.objects.filter(key=f"{REMOVED}:{leaver.pk}").exists()
        )


class RosterFactTests(RosterCase):
    def test_removed_before_the_send_cancels_the_added_message(self) -> None:
        member = self.add()
        self.remove(member)
        self.assert_dropped(self.notice(ADDED, member), "fact_changed")
        self.assert_sent_to(self.notice(REMOVED, member), self.player)

    def test_added_again_before_the_send_cancels_the_removed_message(self) -> None:
        first = self.add()
        self.remove(first)
        second = self.add()
        self.assert_dropped(self.notice(ADDED, first), "fact_changed")
        self.assert_dropped(self.notice(REMOVED, first), "fact_changed")
        self.assert_sent_to(self.notice(ADDED, second), self.player)

    def test_closed_team_drops_the_added_message(self) -> None:
        for status in ("rejected", "withdrawn"):
            with self.subTest(status=status):
                user = make_org_member(self.org)
                SeasonTeam.objects.filter(pk=self.team.pk).update(status="pending")
                notice = self.notice(ADDED, self.add(user))
                SeasonTeam.objects.filter(pk=self.team.pk).update(status=status)
                self.assert_dropped(notice, "fact_changed")

    def test_merged_account_is_messaged_through_its_row(self) -> None:
        keep = make_org_member(self.org)
        for user, discord_id in ((keep, "915951"), (self.player, "915952")):
            user.discordId = discord_id
            user.save(update_fields=["discordId"])
        notice = self.notice(ADDED, self.add())
        merge_discord_accounts(keep, self.player)
        self.assert_sent_to(notice, keep)

    def test_row_without_a_user_is_dropped(self) -> None:
        for key in (ADDED, REMOVED):
            with self.subTest(key=key):
                member = self.add(make_org_member(self.org))
                if key == REMOVED:
                    self.remove(member)
                SeasonTeamMember.objects.filter(pk=member.pk).update(
                    user=None, active=False, left_reason="forgotten"
                )
                self.assert_dropped(self.notice(key, member), "fact_changed")

    def test_departed_player_and_the_actor_get_nothing(self) -> None:
        departed = self.notice(ADDED, self.add())
        OrgUser.objects.filter(user=self.player).update(is_active=False)
        self.assert_dropped(departed, "no_recipients")
        own = self.notice(ADDED, self.add(self.admin, by=self.admin))
        self.assert_dropped(own, "no_recipients")

    def test_text_states_the_outcome_and_escapes_names(self) -> None:
        SeasonTeam.objects.filter(pk=self.team.pk).update(name="@everyone")
        Season.objects.filter(pk=self.season.pk).update(name="Spring")
        member = self.add()
        added = self.assert_sent_to(self.notice(ADDED, member), self.player).dm
        self.remove(member)
        removed = self.assert_sent_to(self.notice(REMOVED, member), self.player).dm
        assert added is not None and removed is not None
        for dm, opening, fact in (
            (added, "You were added to ", ": added to the roster"),
            (removed, "You were removed from ", ": removed from the roster"),
        ):
            with self.subTest(opening=opening):
                self.assertTrue(dm.content.startswith(opening), dm.content)
                self.assertIn(fact, dm.content)
                self.assertIn("Spring", dm.content)
                self.assertNotIn("@everyone", dm.content)
                self.assertTrue(dm.content.endswith(MUTE_FOOTER))
                self.assertIn(f"/seasons/{self.season.pk}/teams", str(dm.components))


class DeclinedTests(RosterCase):
    def setUp(self) -> None:
        super().setUp()
        self.live_season, self.match = self.live(timedelta(days=2))
        assert self.match.team_a is not None and self.match.team_b is not None
        assert self.match.team_a.captain is not None
        self.proposer: CustomUser = self.match.team_a.captain
        self.other = self.match.team_b.captain

    def answer(self, accept: bool) -> RescheduleProposal:
        return respond(self.propose(self.match), self.other, accept)

    def declined(self) -> SeasonNotice:
        proposal = self.answer(False)
        return SeasonNotice.objects.get(key=f"{DECLINED}:{proposal.pk}")

    def test_the_proposing_captain_is_told(self) -> None:
        notice = self.declined()
        plan = self.assert_sent_to(notice, self.proposer)
        assert plan.dm is not None
        proposed_at = RescheduleProposal.objects.get().proposed_at
        assert self.match.scheduled_at is not None and self.match.team_b is not None
        self.assertTrue(
            plan.dm.content.startswith(f"{self.match.team_b.name} declined"),
            plan.dm.content,
        )
        for line in (
            f"Current time: <t:{int(self.match.scheduled_at.timestamp())}:F>",
            f"Declined time: <t:{int(proposed_at.timestamp())}:F>",
        ):
            self.assertIn(line, plan.dm.content)
        self.assertIn("/schedule", str(plan.dm.components))

    def test_accepting_records_no_decline(self) -> None:
        self.answer(True)
        self.assertFalse(SeasonNotice.objects.filter(message_key=DECLINED).exists())

    def test_dropped_once_the_match_moved_or_closed(self) -> None:
        notice = self.declined()
        staff_set_time(self.match, self.admin, timezone.now() + timedelta(days=3))
        self.assert_dropped(notice, "fact_changed")
        SeasonNotice.objects.filter(pk=notice.pk).update(status="pending")
        SeasonMatch.objects.filter(pk=self.match.pk).update(
            scheduled_at=self.match.scheduled_at, status="cancelled"
        )
        self.assert_dropped(notice, "fact_changed")


@override_settings(TEST=False, DISCORD_BOT_TOKEN="test-token")
class OptOutTests(RosterCase):
    def test_muted_member_gets_nothing_and_the_notice_is_done(self) -> None:
        posted: list[dict[str, Any]] = []

        def discord(method: str, url: str, **kw: Any) -> mock.Mock:
            if url.endswith("/messages"):
                posted.append(kw["json"])
            response = mock.Mock(status_code=200)
            response.json.return_value = {"id": "112233445566778899"}
            return response

        listener = make_org_member(self.org)
        for user, discord_id in (
            (self.player, "243497113906970625"),
            (listener, "243497113906970626"),
        ):
            user.discordId = discord_id
            user.save(update_fields=["discordId"])
        set_preference(self.player, group_scope("season_updates"), opted_out=True)
        with (
            ledger_bridge(),
            mock.patch("discordbot.dm.send._rate_limited_request", side_effect=discord),
        ):
            for user, messages in ((self.player, 0), (listener, 1)):
                notice = self.notice(ADDED, self.add(user))
                deliver_season_notice(notice.pk)
                notice.refresh_from_db()
                self.assertEqual((notice.status, notice.reason), ("done", ""))
                self.assertEqual(len(posted), messages)
