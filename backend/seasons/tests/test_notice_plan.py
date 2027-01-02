from datetime import timedelta
from typing import Any

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from org.models import OrgUser
from seasons.models import (
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonNotice,
    SeasonTeam,
)
from seasons.notices.plan import (
    LEASE,
    StaleAttempt,
    finish_notice,
    plan_notice,
)
from seasons.notices.schemas import (
    DmReport,
    DmResult,
    FinishBody,
    NoticeFacts,
    PlanOut,
    default_notifications,
)
from seasons.notices.sweep import claim_due
from seasons.tests.fixtures import (
    make_match,
    make_notice,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)

APPROVED = "season.team_approved"
REJECTED = "season.team_rejected"
REVIEW = "season.result_review"
PROPOSED = "season.reschedule_proposed"


class NoticeCase(TestCase):
    season: Season
    a: SeasonTeam
    b: SeasonTeam
    cap_a: CustomUser
    cap_b: CustomUser
    staff: CustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        cls.now = timezone.now()
        cls.org, cls.league = make_org_league()
        cls.season = make_season(
            cls.league, notifications=default_notifications(), status="regular_season"
        )
        cls.cap_a, cls.cap_b, cls.staff = (make_org_member(cls.org) for _ in range(3))
        cls.a = make_team(cls.season, cls.cap_a)
        cls.b = make_team(cls.season, cls.cap_b)

    def set_team(self, team: SeasonTeam, **fields: Any) -> None:
        SeasonTeam.objects.filter(pk=team.pk).update(**fields)

    def set_match(self, match: SeasonMatch, **fields: Any) -> None:
        SeasonMatch.objects.filter(pk=match.pk).update(**fields)

    def decision(self, key: str = APPROVED, **kw: Any) -> SeasonNotice:
        status = "approved" if key == APPROVED else "rejected"
        self.set_team(self.a, status=status, decided_at=self.now)
        facts = NoticeFacts(
            team_id=self.a.pk, actor_id=self.staff.pk, decided_at=self.now
        )
        return make_notice(self.season, key, facts, now=self.now, **kw)

    def review(self) -> tuple[SeasonMatch, SeasonNotice]:
        match = make_match(
            self.season,
            self.a,
            self.b,
            status="reported",
            reported_at=self.now,
            reported_by_team=self.a,
            reported_by=self.cap_a,
            reported_games=[{"winner_team_id": self.a.pk}] * 2,
        )
        facts = NoticeFacts(
            match_id=match.pk, actor_id=self.cap_a.pk, reported_at=self.now
        )
        return match, make_notice(self.season, REVIEW, facts, now=self.now)

    def propose(self, match: SeasonMatch, status: str = "pending") -> SeasonNotice:
        proposal = RescheduleProposal.objects.create(
            match=match,
            proposed_by_team=self.a,
            proposed_by=self.cap_a,
            proposed_at=self.now + timedelta(days=2),
            status=status,
        )
        facts = NoticeFacts(
            match_id=match.pk, proposal_id=proposal.pk, actor_id=self.cap_a.pk
        )
        return make_notice(self.season, PROPOSED, facts, now=self.now)

    def proposed(self) -> tuple[SeasonMatch, SeasonNotice]:
        match = make_match(
            self.season, self.a, self.b, scheduled_at=self.now + timedelta(days=1)
        )
        return match, self.propose(match)

    def plan(self, notice: SeasonNotice, after: timedelta = timedelta()) -> PlanOut:
        return plan_notice(notice.pk, now=self.now + after)

    def assert_sent_to(self, notice: SeasonNotice, user: CustomUser) -> PlanOut:
        plan = self.plan(notice)
        self.assertEqual(plan.action, "send", plan.reason)
        assert plan.dm is not None
        self.assertEqual(plan.dm.user_ids, [user.pk])
        return plan

    def assert_dropped(self, notice: SeasonNotice, reason: str) -> None:
        plan = self.plan(notice)
        self.assertEqual((plan.action, plan.reason), ("drop", reason))
        self.assertIsNone(plan.dm)
        notice.refresh_from_db()
        self.assertEqual((notice.status, notice.reason), ("dropped", reason))
        self.assertIsNotNone(notice.finished_at)


class FactTests(NoticeCase):
    def test_team_decisions_send_to_the_captain(self) -> None:
        for key in (APPROVED, REJECTED):
            with self.subTest(key=key):
                notice = self.decision(key)
                plan = self.assert_sent_to(notice, self.cap_a)
                assert plan.dm is not None
                self.assertEqual(plan.dm.organization_id, self.org.pk)
                self.assertEqual(plan.dm.season_id, self.season.pk)
                self.assertEqual(
                    plan.dm.context,
                    {
                        "notice_id": notice.pk,
                        "message_key": key,
                        "match_id": None,
                        "team_id": self.a.pk,
                    },
                )

    def test_changed_team_decision_is_dropped(self) -> None:
        later = self.now + timedelta(microseconds=1)
        for key, change in (
            (APPROVED, {"status": "withdrawn"}),
            (APPROVED, {"status": "rejected"}),
            (APPROVED, {"decided_at": later}),
            (APPROVED, {"decided_at": None}),
            (REJECTED, {"status": "approved"}),
            (REJECTED, {"decided_at": later}),
        ):
            with self.subTest(key=key, change=change):
                notice = self.decision(key)
                self.set_team(self.a, **change)
                self.assert_dropped(notice, "fact_changed")

    def test_result_review_sends_to_the_captain_who_did_not_report(self) -> None:
        match, notice = self.review()
        plan = self.assert_sent_to(notice, self.cap_b)
        assert plan.dm is not None
        self.assertEqual(plan.dm.context["match_id"], match.pk)
        self.assertEqual(plan.dm.context["team_id"], self.b.pk)

    def test_settled_report_is_dropped(self) -> None:
        match, notice = self.review()
        original = SeasonMatch.objects.filter(pk=match.pk).values().get()
        for change in (
            {"status": "completed"},
            {"status": "forfeit"},
            {"status": "cancelled"},
            {"status": "scheduled"},
            {"report_response": "acknowledged"},
            {"report_response": "disputed"},
            {"reported_at": self.now + timedelta(seconds=1)},
        ):
            with self.subTest(change=change):
                self.set_match(match, **(original | change))
                SeasonNotice.objects.filter(pk=notice.pk).update(status="pending")
                self.assert_dropped(notice, "fact_changed")

    def test_proposal_sends_to_the_other_captain(self) -> None:
        _, notice = self.proposed()
        self.assert_sent_to(notice, self.cap_b)

    def test_closed_proposal_is_dropped(self) -> None:
        _, notice = self.proposed()
        for status in ("withdrawn", "superseded", "accepted", "declined"):
            with self.subTest(status=status):
                RescheduleProposal.objects.update(status=status)
                SeasonNotice.objects.filter(pk=notice.pk).update(status="pending")
                self.assert_dropped(notice, "fact_changed")

    def test_proposal_for_a_settled_or_past_match_is_dropped(self) -> None:
        match, notice = self.proposed()
        original = SeasonMatch.objects.filter(pk=match.pk).values().get()
        for change in (
            {"status": "cancelled"},
            {"status": "forfeit"},
            {"status": "completed"},
            {"status": "reported"},
            {"scheduled_at": self.now},
            {"scheduled_at": None},
        ):
            with self.subTest(change=change):
                self.set_match(match, **(original | change))
                SeasonNotice.objects.filter(pk=notice.pk).update(status="pending")
                self.assert_dropped(notice, "fact_changed")

    def test_match_notices_are_dropped_once_the_season_is_over(self) -> None:
        for make in (self.review, self.proposed):
            with self.subTest(make=make.__name__):
                _, notice = make()
                Season.objects.update(status="cancelled")
                self.assert_dropped(notice, "fact_changed")
                Season.objects.update(status="regular_season")
                SeasonMatch.objects.all().delete()


class RecipientTests(NoticeCase):
    def test_new_captain_gets_the_message(self) -> None:
        _, notice = self.review()
        new = make_org_member(self.org)
        self.set_team(self.b, captain=new)
        self.assert_sent_to(notice, new)

    def test_departed_captain_gets_nothing(self) -> None:
        _, review = self.review()
        rejected = self.decision(REJECTED)
        OrgUser.objects.filter(user__in=[self.cap_a, self.cap_b]).update(
            is_active=False
        )
        self.assert_dropped(review, "no_recipients")
        self.assert_dropped(rejected, "no_recipients")

    def test_withdrawn_team_gets_nothing(self) -> None:
        _, notice = self.review()
        self.set_team(self.b, status="withdrawn")
        self.assert_dropped(notice, "no_recipients")

    def test_team_without_a_captain(self) -> None:
        notice = self.decision()
        self.set_team(self.a, captain=None)
        self.assert_dropped(notice, "no_recipients")

    def test_actor_is_never_a_recipient(self) -> None:
        for key in (APPROVED, REJECTED):
            notice = self.decision(key)
            facts = {**notice.facts, "actor_id": self.cap_a.pk}
            SeasonNotice.objects.filter(pk=notice.pk).update(facts=facts)
            self.assert_dropped(notice, "no_recipients")


class SwitchTests(NoticeCase):
    def set_config(self, **fields: object) -> None:
        Season.objects.update(notifications=default_notifications() | fields)

    def test_each_switch_has_its_own_reason(self) -> None:
        notice = self.decision()
        self.set_config(enabled=False)
        self.assert_dropped(notice, "notifications_off")

        notice = self.decision()
        self.set_config(messages=[{"key": APPROVED, "enabled": False}])
        self.assert_dropped(notice, "message_off")

        notice = self.decision()
        self.set_config()
        LeagueSeasonSettings.objects.update(enabled=False)
        self.assert_dropped(notice, "seasons_off")

    def test_expired(self) -> None:
        self.assert_dropped(self.decision(expires_at=self.now), "expired")

    def test_row_the_running_code_cannot_read(self) -> None:
        notice = self.decision()
        SeasonNotice.objects.update(message_key="season.gone")
        self.assert_dropped(notice, "unknown_message")
        notice = self.decision()
        SeasonNotice.objects.filter(pk=notice.pk).update(facts={"nope": 1})
        with self.assertLogs(level="ERROR"):
            self.assert_dropped(notice, "bad_facts")

    def test_custom_text_is_used(self) -> None:
        self.set_config(messages=[{"key": APPROVED, "custom_text": "Hi {team}!"}])
        plan = self.assert_sent_to(self.decision(), self.cap_a)
        assert plan.dm is not None
        self.assertTrue(plan.dm.content.startswith(f"Hi {self.a.name}!\n\n"))


class ProposalCapTests(NoticeCase):
    def earlier(self, status: str, count: int = 3) -> SeasonMatch:
        match = make_match(
            self.season, self.a, self.b, scheduled_at=self.now + timedelta(days=1)
        )
        for _ in range(count):
            self.propose(match, status)
        return match

    def test_three_withdrawn_proposals_drop_the_fourth(self) -> None:
        self.assert_dropped(self.propose(self.earlier("withdrawn")), "rate_limited")

    def test_two_withdrawn_or_three_declined_do_not(self) -> None:
        for status, count in (("withdrawn", 2), ("declined", 3)):
            with self.subTest(status=status):
                match = self.earlier(status, count)
                self.assert_sent_to(self.propose(match), self.cap_b)
                SeasonMatch.objects.all().delete()

    def test_old_and_other_team_withdrawals_do_not_count(self) -> None:
        match = self.earlier("withdrawn")
        withdrawn = RescheduleProposal.objects.filter(status="withdrawn")
        withdrawn.update(proposed_by_team=self.b)
        self.assert_sent_to(self.propose(match), self.cap_b)
        RescheduleProposal.objects.filter(status="pending").delete()
        withdrawn.update(
            proposed_by_team=self.a, created_at=self.now - timedelta(hours=25)
        )
        self.assert_sent_to(self.propose(match), self.cap_b)


def report(status: str, **kw: Any) -> DmReport:
    kw.setdefault("from_ledger", True)
    return DmReport(results=[DmResult(user_id=1, status=status, **kw)])


class AttemptTests(NoticeCase):
    def finish(
        self,
        notice: SeasonNotice,
        token: str,
        dm: DmReport | None,
        after: timedelta = timedelta(),
    ) -> None:
        finish_notice(
            notice.pk, FinishBody(attempt_token=token, dm=dm), now=self.now + after
        )
        notice.refresh_from_db()

    def test_a_leased_notice_refuses_a_second_plan(self) -> None:
        notice = self.decision()
        first = self.plan(notice)
        second = self.plan(notice, LEASE - timedelta(seconds=1))
        self.assertEqual((second.action, second.reason), ("refused", "leased"))
        self.assertEqual(second.attempt_token, "")
        notice.refresh_from_db()
        self.assertEqual(notice.attempts, 1)
        self.assertEqual(notice.attempt_token, first.attempt_token)

    def test_takeover_after_the_lease_makes_the_old_token_stale(self) -> None:
        notice = self.decision()
        first = self.plan(notice)
        second = self.plan(notice, LEASE)
        self.assertEqual(second.action, "send")
        self.assertNotEqual(second.attempt_token, first.attempt_token)
        before = SeasonNotice.objects.values().get(pk=notice.pk)
        with self.assertRaises(StaleAttempt):
            self.finish(notice, first.attempt_token, report("sent"))
        self.assertEqual(SeasonNotice.objects.values().get(pk=notice.pk), before)

    def test_plan_refuses_early_and_finished_notices(self) -> None:
        early = self.decision(next_attempt_at=self.now + timedelta(seconds=1))
        self.assertEqual(self.plan(early).reason, "not_due")
        done = self.decision(status="done")
        self.assertEqual(self.plan(done).reason, "not_pending")

    def test_worker_death_on_the_last_attempt_fails_the_notice(self) -> None:
        notice = self.decision()
        for n in range(5):
            self.assertEqual(self.plan(notice, LEASE * n).action, "send")
        plan = self.plan(notice, LEASE * 5)
        self.assertEqual((plan.action, plan.reason), ("drop", "attempts_exhausted"))
        notice.refresh_from_db()
        self.assertEqual((notice.status, notice.attempts), ("failed", 5))

    def test_final_results_finish_the_notice(self) -> None:
        for dm in (
            report("sent"),
            report("unknown"),
            report("skipped_test_mode"),
            report("skipped_no_discord", from_ledger=False),
            report("suppressed_opt_out", from_ledger=False),
            report("unknown_recipient", from_ledger=False),
            report("duplicate", from_ledger=False),
            report("duplicate", ledger_status="sent"),
            report("duplicate", ledger_status="failed"),
            report("duplicate", ledger_status="unknown"),
        ):
            with self.subTest(result=dm.results[0]):
                notice = self.decision()
                self.finish(notice, self.plan(notice).attempt_token, dm)
                self.assertEqual((notice.status, notice.dm_done), ("done", True))
                self.assertEqual(notice.attempt_token, "")
                self.assertIsNone(notice.lease_until)

    def test_unsettled_results_are_retried(self) -> None:
        sent = report("sent").results
        for dm, minutes in (
            (report("failed"), 2),
            (report("plan_unavailable", from_ledger=False), 2),
            (report("ledger_unavailable"), 2),
            (DmReport(results=sent, auth_rejected=True), 2),
            (DmReport(results=sent, unrecorded=1), 2),
            (DmReport(results=[]), 2),
            (None, 2),
            (report("duplicate", ledger_status="pending"), 12),
            (report("duplicate"), 12),
        ):
            with self.subTest(dm=dm):
                notice = self.decision(enqueued_at=self.now)
                self.finish(notice, self.plan(notice).attempt_token, dm)
                self.assertEqual((notice.status, notice.dm_done), ("pending", False))
                self.assertEqual(
                    notice.next_attempt_at, self.now + timedelta(minutes=minutes)
                )
                self.assertIsNone(notice.lease_until)
                self.assertIsNone(notice.enqueued_at)

    def test_one_held_claim_makes_everyone_wait(self) -> None:
        notice = self.decision()
        dm = DmReport(
            results=[
                *report("failed").results,
                *report("duplicate", ledger_status="pending").results,
            ]
        )
        self.finish(notice, self.plan(notice).attempt_token, dm)
        self.assertEqual(notice.next_attempt_at, self.now + timedelta(minutes=12))

    def test_retry_schedule_ends_in_failed(self) -> None:
        notice = self.decision()
        after = timedelta()
        for minutes in (2, 10, 30, 60):
            token = self.plan(notice, after).attempt_token
            self.finish(notice, token, report("failed"), after)
            self.assertEqual(
                notice.next_attempt_at, self.now + after + timedelta(minutes=minutes)
            )
            after += timedelta(minutes=minutes)
        token = self.plan(notice, after).attempt_token
        self.finish(notice, token, report("failed"), after)
        self.assertEqual((notice.status, notice.reason), ("failed", "dm_failed"))
        self.assertEqual(notice.attempts, 5)


class SweepTests(NoticeCase):
    def test_returns_only_rows_that_need_a_task(self) -> None:
        second = timedelta(seconds=1)
        two = timedelta(minutes=2)
        wanted = [
            self.decision().pk,
            self.decision(enqueued_at=self.now - two).pk,
            self.decision(lease_until=self.now).pk,
        ]
        for skipped in (
            {"lease_until": self.now + second},
            {"next_attempt_at": self.now + second},
            {"enqueued_at": self.now - two + second},
            {"status": "done"},
            {"status": "dropped"},
            {"status": "failed"},
        ):
            self.decision(**skipped)
        self.assertEqual(claim_due(self.now), wanted)
        stamps = SeasonNotice.objects.filter(pk__in=wanted).values_list(
            "enqueued_at", flat=True
        )
        self.assertEqual(set(stamps), {self.now})
        self.assertEqual(claim_due(self.now), [])

    def test_limit_takes_the_oldest_first(self) -> None:
        late = self.decision()
        early = self.decision(next_attempt_at=self.now - timedelta(hours=1))
        self.assertEqual(claim_due(self.now, limit=1), [early.pk])
        self.assertEqual(claim_due(self.now, limit=1), [late.pk])
