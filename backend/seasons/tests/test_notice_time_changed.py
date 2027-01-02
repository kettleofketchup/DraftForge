from datetime import datetime, timedelta

from django.utils import timezone

from app.models import CustomUser
from org.models import OrgUser
from seasons.models import (
    Season,
    SeasonMatch,
    SeasonNotice,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.notices.emit import stamp
from seasons.notices.plan import plan_notice
from seasons.notices.render import MUTE_FOOTER
from seasons.notices.schemas import (
    DmPart,
    MessageConfig,
    NoticeFacts,
    NotificationConfig,
    RecipientsLiteral,
)
from seasons.services.reschedule import respond, staff_set_time
from seasons.tests.fixtures import make_org_member
from seasons.tests.test_notice_emit import EmitCase

CHANGED = "season.match_time_changed"


def instant(at: datetime) -> str:
    return f"<t:{int(at.timestamp())}:F>"


class TimeChangedCase(EmitCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = timezone.now()
        self.season, self.match = self.live(timedelta(days=2))
        assert self.match.scheduled_at is not None
        self.old_time: datetime = self.match.scheduled_at
        self.new_time = self.now + timedelta(days=3)
        a, b = self.match.team_a, self.match.team_b
        assert a is not None and b is not None
        assert a.captain is not None and b.captain is not None
        self.a, self.b = a, b
        self.captain_a: CustomUser = a.captain
        self.captain_b: CustomUser = b.captain
        self.player_a = self.join(a)
        self.player_b = self.join(b)

    def join(self, team: SeasonTeam, role: str = "player") -> CustomUser:
        user = make_org_member(self.org)
        SeasonTeamMember.objects.create(team=team, user=user, role=role)
        return user

    def send_to(self, recipients: RecipientsLiteral) -> None:
        config = NotificationConfig(
            messages=[MessageConfig(key=CHANGED, recipients=recipients)]
        )
        Season.objects.filter(pk=self.season.pk).update(
            notifications=config.model_dump(mode="json")
        )

    def accept(self) -> None:
        respond(self.propose(self.match), self.captain_b, True, now=self.now)

    def staff_move(
        self,
        at: datetime | None = None,
        *,
        by: CustomUser | None = None,
        after: timedelta = timedelta(),
    ) -> SeasonNotice:
        now = self.now + after
        staff_set_time(self.match, by or self.admin, at or self.new_time, now=now)
        return self.notice(now)

    def notice(self, now: datetime | None = None) -> SeasonNotice:
        key = f"{CHANGED}:{self.match.pk}:{stamp(now or self.now)}"
        return SeasonNotice.objects.get(key=key)

    def sent(self, notice: SeasonNotice) -> DmPart:
        plan = plan_notice(notice.pk)
        self.assertEqual(plan.action, "send", plan.reason)
        assert plan.dm is not None
        return plan.dm

    def assert_sent_to(self, notice: SeasonNotice, *users: CustomUser) -> None:
        self.assertCountEqual(self.sent(notice).user_ids, [u.pk for u in users])

    def assert_dropped(
        self, notice: SeasonNotice, reason: str, *, now: datetime | None = None
    ) -> None:
        plan = plan_notice(notice.pk, now=now)
        self.assertEqual((plan.action, plan.reason), ("drop", reason))


class TimeChangedEmitTests(TimeChangedCase):
    def test_accepting_records_the_agreed_time(self) -> None:
        proposal = self.propose(self.match)
        respond(proposal, self.captain_b, True, now=self.now)
        self.assertEqual(
            NoticeFacts.model_validate(self.notice().facts),
            NoticeFacts(
                match_id=self.match.pk,
                actor_id=self.captain_b.pk,
                old_time=self.old_time,
                new_time=proposal.proposed_at,
                by_staff=False,
            ),
        )

    def test_declining_records_nothing(self) -> None:
        respond(self.propose(self.match), self.captain_b, False, now=self.now)
        self.assertFalse(SeasonNotice.objects.filter(message_key=CHANGED).exists())

    def test_staff_time_records_who_set_it(self) -> None:
        self.assertEqual(
            NoticeFacts.model_validate(self.staff_move().facts),
            NoticeFacts(
                match_id=self.match.pk,
                actor_id=self.admin.pk,
                old_time=self.old_time,
                new_time=self.new_time,
                by_staff=True,
            ),
        )

    def test_only_a_move_is_news(self) -> None:
        for name, before in (("first time", None), ("same time", self.new_time)):
            with self.subTest(name):
                SeasonMatch.objects.filter(pk=self.match.pk).update(scheduled_at=before)
                staff_set_time(self.match, self.admin, self.new_time)
                self.assertFalse(SeasonNotice.objects.exists())


class TimeChangedRecipientTests(TimeChangedCase):
    def test_both_rosters_by_default(self) -> None:
        substitute = self.join(self.b, "substitute")
        former = self.join(self.a)
        SeasonTeamMember.objects.filter(user=former).update(
            active=False, left_reason="removed"
        )
        departed = self.join(self.a)
        OrgUser.objects.filter(user=departed).update(is_active=False)
        self.assert_sent_to(
            self.staff_move(),
            self.captain_a,
            self.player_a,
            self.captain_b,
            self.player_b,
            substitute,
        )

    def test_captains_only_is_always_honoured(self) -> None:
        self.sent(self.staff_move())
        self.send_to("captains")
        later = self.staff_move(
            self.new_time + timedelta(hours=1), after=timedelta(minutes=1)
        )
        self.assert_sent_to(later, self.captain_a, self.captain_b)

    def test_departed_captain_is_left_out(self) -> None:
        self.send_to("captains")
        OrgUser.objects.filter(user=self.captain_a).update(is_active=False)
        self.assert_sent_to(self.staff_move(), self.captain_b)

    def test_the_proposer_hears_that_it_was_accepted(self) -> None:
        self.send_to("captains")
        self.accept()
        self.assert_sent_to(self.notice(), self.captain_a)

    def test_the_actor_is_left_out_of_the_roster(self) -> None:
        self.accept()
        self.assert_sent_to(self.notice(), self.captain_a, self.player_a, self.player_b)

    def test_league_without_an_organization(self) -> None:
        notice = self.staff_move()
        league = self.season.league
        type(league).objects.filter(pk=league.pk).update(organization=None)
        self.assertEqual(len(self.sent(notice).user_ids), 4)


class TimeChangedFactTests(TimeChangedCase):
    def test_moved_again_drops_the_first(self) -> None:
        first = self.staff_move()
        second = self.staff_move(
            self.new_time + timedelta(hours=1), after=timedelta(minutes=1)
        )
        self.assert_dropped(first, "fact_changed")
        self.assertEqual(len(self.sent(second).user_ids), 4)

    def test_dropped_once_the_match_is_closed(self) -> None:
        for status in ("cancelled", "reported", "completed", "forfeit"):
            with self.subTest(status=status):
                SeasonNotice.objects.all().delete()
                SeasonMatch.objects.filter(pk=self.match.pk).update(
                    status="scheduled", scheduled_at=self.old_time
                )
                notice = self.staff_move()
                SeasonMatch.objects.filter(pk=self.match.pk).update(status=status)
                self.assert_dropped(notice, "fact_changed")

    def test_dropped_once_the_new_time_passed(self) -> None:
        notice = self.staff_move(self.now + timedelta(hours=3))
        self.assert_dropped(notice, "fact_changed", now=self.now + timedelta(hours=4))

    def test_dropped_when_either_team_withdrew(self) -> None:
        for team in (self.a, self.b):
            with self.subTest(team=team.name):
                SeasonNotice.objects.all().delete()
                SeasonMatch.objects.filter(pk=self.match.pk).update(
                    scheduled_at=self.old_time
                )
                notice = self.staff_move()
                SeasonTeam.objects.filter(pk=team.pk).update(status="withdrawn")
                self.assert_dropped(notice, "fact_changed")
                SeasonTeam.objects.filter(pk=team.pk).update(status="approved")


class TimeChangedTextTests(TimeChangedCase):
    def test_text_gives_both_times_and_who_decided(self) -> None:
        dm = self.sent(self.staff_move())
        for line in (
            f"Your match {self.a.name} vs {self.b.name} moved to a new time.",
            f"Old time: {instant(self.old_time)}",
            f"New time: {instant(self.new_time)}",
            "Staff set this time.",
        ):
            self.assertIn(line, dm.content.splitlines())
        self.assertTrue(dm.content.endswith(MUTE_FOOTER))
        self.assertIn(f"/seasons/{self.season.pk}/schedule", str(dm.components))
        self.assertEqual(dm.context["match_id"], self.match.pk)
        self.assertIsNone(dm.context["team_id"])

    def test_accepted_proposal_says_the_captains_agreed(self) -> None:
        self.accept()
        content = self.sent(self.notice()).content
        self.assertIn("The captains agreed on this time.", content)
        self.assertNotIn("Staff", content)

    def test_custom_text_fills_both_times(self) -> None:
        config = NotificationConfig(
            messages=[MessageConfig(key=CHANGED, custom_text="{old_time} > {new_time}")]
        )
        Season.objects.filter(pk=self.season.pk).update(
            notifications=config.model_dump(mode="json")
        )
        content = self.sent(self.staff_move()).content
        opening = content.splitlines()[0]
        self.assertTrue(opening.startswith(instant(self.old_time)), opening)
        self.assertTrue(opening.endswith(instant(self.new_time)), opening)
