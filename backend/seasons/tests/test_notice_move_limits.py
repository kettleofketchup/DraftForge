from datetime import datetime, timedelta

from seasons.models import RescheduleProposal, SeasonMatch, SeasonNotice
from seasons.notices.limits import CAPTAIN_MOVES_MAX
from seasons.notices.reminders import create_due_reminders
from seasons.notices.schemas import PlanOut
from seasons.notices.sweep import claim_due
from seasons.services.reschedule import propose, respond, staff_set_time
from seasons.tests.test_notice_channel_delivery import CHANNEL, ROLE, ChannelCase
from seasons.tests.test_notice_reminders import (
    CHANGED,
    DAY,
    HOUR,
    MINUTE,
    REMINDER,
    reminder,
)


class CaptainMoveCapTests(ChannelCase):
    def setUp(self) -> None:
        super().setUp()
        self.match = self.match_in(2 * DAY)
        self.elapsed = timedelta()
        self.set_recipients("roster")

    def set_recipients(self, moved: str) -> None:
        """Who hears of a move; reminders go to everyone and ping in a channel."""
        self.configure(
            {"key": CHANGED, "recipients": moved},
            reminder(delivery="both", channel_id=CHANNEL, mention_role_id=ROLE),
        )

    def tick(self) -> datetime:
        self.elapsed += MINUTE
        return self.now + self.elapsed

    def captains_move(self, delta: timedelta) -> None:
        now = self.tick()
        proposal = propose(self.match, self.captains[0], self.now + delta, now=now)
        respond(proposal, self.captains[1], True, now=now)

    def staff_move(self, delta: timedelta) -> None:
        now = self.tick()
        staff_set_time(self.match, self.admin, self.now + delta, now=now)

    def use_up_the_moves(self) -> None:
        for n in range(CAPTAIN_MOVES_MAX):
            self.captains_move(5 * HOUR + n * MINUTE)
        SeasonNotice.objects.update(status="done")

    def newest(self, key: str) -> SeasonNotice:
        return SeasonNotice.objects.filter(message_key=key).latest("pk")

    def plan_newest(self, key: str, after: timedelta = MINUTE) -> PlanOut:
        return self.plan(self.newest(key), self.elapsed + after)

    def assert_posts_and_pings(self, plan: PlanOut) -> None:
        self.assertEqual(plan.action, "send", plan.reason)
        assert plan.channel is not None
        self.assertEqual(plan.channel.allowed_mentions["roles"], [ROLE])

    def test_moves_up_to_the_cap_are_announced_at_once(self) -> None:
        self.assertEqual(CAPTAIN_MOVES_MAX, 3)
        for n in range(3):
            with self.subTest(move=n + 1):
                self.captains_move(5 * HOUR + n * MINUTE)
                self.assertIsNotNone(self.plan_newest(CHANGED).dm)
                self.assert_posts_and_pings(self.plan_newest(REMINDER))

    def test_a_further_move_waits_and_never_posts(self) -> None:
        self.use_up_the_moves()
        self.captains_move(4 * HOUR)
        late = self.plan_newest(REMINDER)
        self.assertEqual((late.action, late.reason), ("drop", "rate_limited"))

        held = self.plan_newest(CHANGED)
        self.assertEqual((held.action, held.reason), ("refused", "held"))
        notice = self.newest(CHANGED)
        self.assertEqual((notice.status, notice.attempts), ("pending", 0))
        due = self.now + self.elapsed + (4 * HOUR - self.elapsed) / 2
        self.assertEqual(notice.next_attempt_at, due)
        self.assertNotIn(notice.pk, claim_due(due - MINUTE))
        self.assertIn(notice.pk, claim_due(due))
        plan = self.plan(notice, due - self.now)
        self.assertEqual(plan.action, "send", plan.reason)
        assert plan.dm is not None
        # Everyone but the captain who accepted.
        self.assertEqual(len(plan.dm.user_ids), 3)

    def test_only_the_last_of_many_moves_is_sent(self) -> None:
        self.use_up_the_moves()
        for n in range(6):
            self.captains_move((6 + n % 2) * HOUR)
            self.assertEqual(self.plan_newest(CHANGED).reason, "held")
        pending = SeasonNotice.objects.filter(message_key=CHANGED, status="pending")
        plans = [self.plan(n, self.elapsed + 2 * HOUR) for n in pending.order_by("pk")]
        self.assertEqual([p.action for p in plans], ["drop"] * 5 + ["send"])

    def test_late_reminder_that_players_depend_on_is_kept(self) -> None:
        self.set_recipients("captains")
        self.use_up_the_moves()
        self.captains_move(4 * HOUR)
        self.assertEqual(self.plan_newest(REMINDER).reason, "held")
        plan = self.plan_newest(REMINDER, 2 * HOUR)
        self.assertEqual(plan.action, "send", plan.reason)
        self.assertIsNone(plan.channel)
        assert plan.dm is not None
        self.assertEqual(len(plan.dm.user_ids), 4)

    def test_moves_into_an_open_lead_window_are_capped_too(self) -> None:
        self.use_up_the_moves()
        self.captains_move(DAY)
        self.assertEqual(create_due_reminders(self.now + self.elapsed), 1)
        self.assertEqual(self.plan_newest(REMINDER).reason, "held")
        plan = self.plan_newest(REMINDER, 2 * HOUR)
        self.assertEqual(plan.action, "send", plan.reason)
        self.assertIsNone(plan.channel)
        self.assertIsNotNone(plan.dm)

    def test_staff_moves_are_never_capped(self) -> None:
        for n in range(CAPTAIN_MOVES_MAX + 2):
            self.staff_move(5 * HOUR + n * MINUTE)
            self.assertIsNotNone(self.plan_newest(CHANGED).dm)
            self.assert_posts_and_pings(self.plan_newest(REMINDER))
        for n in range(CAPTAIN_MOVES_MAX + 1):
            self.captains_move(6 * HOUR + n * MINUTE)
        self.assertEqual(self.plan_newest(CHANGED).reason, "held")
        self.staff_move(4 * HOUR)
        self.assertIsNotNone(self.plan_newest(CHANGED).dm)
        self.assert_posts_and_pings(self.plan_newest(REMINDER))

    def test_old_moves_and_other_matches_do_not_count(self) -> None:
        other = self.match_in(2 * DAY)
        for changes in (
            {"responded_at": self.now - DAY},
            {"match_id": other.pk},
            {"status": "declined"},
        ):
            with self.subTest(changes=list(changes)):
                RescheduleProposal.objects.all().delete()
                self.use_up_the_moves()
                oldest = RescheduleProposal.objects.earliest("responded_at")
                RescheduleProposal.objects.filter(pk=oldest.pk).update(**changes)
                self.captains_move(4 * HOUR)
                self.assert_posts_and_pings(self.plan_newest(REMINDER))

    def test_reminders_post_again_once_the_time_has_settled(self) -> None:
        self.use_up_the_moves()
        self.captains_move(3 * DAY)
        self.elapsed = 2 * DAY
        self.assertEqual(create_due_reminders(self.now + self.elapsed), 1)
        self.assert_posts_and_pings(self.plan_newest(REMINDER))
        self.assertEqual(SeasonMatch.objects.get().status, "scheduled")
