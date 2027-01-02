from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from django.utils import timezone

from seasons.api_schemas import ResultRequest
from seasons.models import (
    LeagueSeasonSettings,
    Season,
    SeasonMatch,
    SeasonNotice,
    SeasonTeam,
)
from seasons.notices.emit import emit_many, stamp
from seasons.notices.plan import finish_notice, plan_notice
from seasons.notices.reminders import (
    REMINDER_RETRY,
    catch_up_items,
    create_due_reminders,
    send_window,
)
from seasons.notices.render import MUTE_FOOTER
from seasons.notices.schemas import (
    DmPart,
    DmReport,
    DmResult,
    FinishBody,
    NoticeFacts,
)
from seasons.notices.sweep import run_sweep
from seasons.services.lifecycle import transition
from seasons.services.reschedule import propose, respond, staff_set_time
from seasons.services.results import enter_result
from seasons.services.schedule import generate, generate_next_swiss_round
from seasons.tests.fixtures import (
    SCHEDULE_START,
    complete_round,
    make_closed_season,
    make_match,
    make_org_member,
    make_season,
    make_team,
    round_slot,
    start_season,
)
from seasons.tests.test_notice_emit import EmitCase

REMINDER = "season.match_reminder"
CHANGED = "season.match_time_changed"
MINUTE = timedelta(minutes=1)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
EVENING_BEFORE = timedelta(hours=20)


def config(*messages: dict[str, object]) -> dict[str, object]:
    return {"schema_version": 1, "enabled": True, "messages": list(messages)}


def reminder(**fields: object) -> dict[str, object]:
    return {"key": REMINDER, **fields}


def moved_off() -> dict[str, object]:
    return {"key": CHANGED, "enabled": False}


class ReminderCase(EmitCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = timezone.now()
        self.season = make_season(
            self.league, notifications=self.notifications, status="regular_season"
        )
        self.captains = [make_org_member(self.org) for _ in range(2)]
        self.players = [make_org_member(self.org) for _ in range(2)]
        self.a, self.b = (
            make_team(self.season, captain, [player])
            for captain, player in zip(self.captains, self.players, strict=True)
        )

    def configure(self, *messages: dict[str, object]) -> None:
        Season.objects.filter(pk=self.season.pk).update(notifications=config(*messages))

    def match_in(self, delta: timedelta, **kw: Any) -> SeasonMatch:
        at = self.now + delta
        kw.setdefault("position", SeasonMatch.objects.count() + 1)
        return make_match(
            self.season, self.a, self.b, scheduled_at=at, default_slot_at=at, **kw
        )

    def key(self, match: SeasonMatch, lead: int | str) -> str:
        assert match.scheduled_at is not None
        teams = f"{match.team_a_id}-{match.team_b_id}"
        return f"{REMINDER}:{match.pk}:{teams}:{stamp(match.scheduled_at)}:{lead}"

    def reminder_keys(self) -> list[str]:
        rows = SeasonNotice.objects.filter(message_key=REMINDER).order_by("pk")
        return list(rows.values_list("key", flat=True))

    def assert_late(self, *matches: SeasonMatch) -> None:
        for match in matches:
            match.refresh_from_db()
        late = f"late:{stamp(self.now)}"
        self.assertEqual(self.reminder_keys(), [self.key(m, late) for m in matches])

    def sent(self, notice: SeasonNotice, now: datetime) -> DmPart:
        plan = plan_notice(notice.pk, now=now)
        self.assertEqual(plan.action, "send", plan.reason)
        assert plan.dm is not None
        return plan.dm


class DueReminderTests(ReminderCase):
    def test_window_is_half_the_lead_up_to_an_hour(self) -> None:
        for lead, window in (
            (15 * MINUTE, 7.5 * MINUTE),
            (HOUR, 30 * MINUTE),
            (2 * HOUR, HOUR),
            (DAY, HOUR),
        ):
            with self.subTest(lead=lead):
                self.assertEqual(send_window(lead), window)

    def test_each_lead_gets_one_reminder_at_its_time(self) -> None:
        self.configure(reminder(lead_minutes=[1440, 60]))
        match = self.match_in(2 * DAY)
        day_before, hour_before = self.now + DAY, self.now + 2 * DAY - HOUR
        for at, created in (
            (day_before - MINUTE, 0),
            (day_before, 1),
            (day_before + MINUTE, 0),
            (day_before + HOUR, 0),
            (hour_before - MINUTE, 0),
            (hour_before, 1),
            (hour_before + MINUTE, 0),
        ):
            with self.subTest(at=at - self.now):
                self.assertEqual(create_due_reminders(at), created)
        self.assertEqual(
            self.reminder_keys(), [self.key(match, 1440), self.key(match, 60)]
        )
        first = SeasonNotice.objects.get(key=self.key(match, 1440))
        self.assertEqual(
            NoticeFacts.model_validate(first.facts),
            NoticeFacts(
                match_id=match.pk,
                round=match.round,
                team_a_id=self.a.pk,
                team_b_id=self.b.pk,
                scheduled_at=match.scheduled_at,
                lead=1440,
            ),
        )
        self.assertEqual(first.expires_at, day_before + HOUR)
        self.assertEqual(first.next_attempt_at, day_before)
        self.assertIsNone(first.enqueued_at)

    def test_match_first_seen_inside_several_windows_gets_one_reminder(self) -> None:
        self.configure(reminder(lead_minutes=[60, 50, 45]))
        match = self.match_in(40 * MINUTE)
        for minute in range(40):
            create_due_reminders(self.now + minute * MINUTE)
        self.assertEqual(self.reminder_keys(), [self.key(match, 45)])
        notice = SeasonNotice.objects.get()
        self.assertEqual(notice.expires_at, self.now + 17.5 * MINUTE)

    def test_overlapping_windows_that_open_in_turn_each_remind(self) -> None:
        self.configure(reminder(lead_minutes=[60, 50, 45]))
        match = self.match_in(DAY)
        for minute in range(24 * 60 - 61, 24 * 60):
            create_due_reminders(self.now + minute * MINUTE)
        self.assertEqual(
            self.reminder_keys(), [self.key(match, lead) for lead in (60, 50, 45)]
        )

    def test_outage_longer_than_the_window_sends_nothing(self) -> None:
        self.match_in(DAY - HOUR)
        self.assertEqual(create_due_reminders(self.now), 0)
        self.assertEqual(create_due_reminders(self.now - MINUTE), 1)

    def test_only_matches_that_will_be_played(self) -> None:
        match = self.match_in(DAY)
        cases: list[tuple[str, Any, dict[str, object], dict[str, object]]] = [
            (f"match {status}", match, {"status": status}, {"status": "scheduled"})
            for status in ("reported", "completed", "forfeit", "cancelled")
        ]
        cases += [
            (
                f"season {status}",
                self.season,
                {"status": status},
                {"status": "playoffs"},
            )
            for status in ("registration_closed", "completed", "cancelled")
        ]
        cases += [
            ("one team", match, {"team_b": None}, {"team_b": self.b}),
            ("withdrawn a", self.a, {"status": "withdrawn"}, {"status": "approved"}),
            ("withdrawn b", self.b, {"status": "withdrawn"}, {"status": "approved"}),
            (
                "seasons off",
                LeagueSeasonSettings.objects.get(league=self.league),
                {"enabled": False},
                {"enabled": True},
            ),
            (
                "reminders off",
                self.season,
                {"notifications": config(reminder(enabled=False))},
                {"notifications": config()},
            ),
            (
                "messages off",
                self.season,
                {"notifications": config() | {"enabled": False}},
                {"notifications": config()},
            ),
        ]
        for name, obj, change, undo in cases:
            with self.subTest(name):
                rows = type(obj).objects.filter(pk=obj.pk)
                rows.update(**change)
                self.assertEqual(create_due_reminders(self.now), 0)
                rows.update(**undo)
        self.assertEqual(create_due_reminders(self.now), 1)

    def test_sweep_queues_what_it_creates(self) -> None:
        match = self.match_in(DAY)
        ids = run_sweep(self.now)
        notice = SeasonNotice.objects.get(key=self.key(match, 1440))
        self.assertEqual(ids, [notice.pk])
        self.assertEqual(notice.enqueued_at, self.now)

    def test_failed_reminders_do_not_stop_the_sweep(self) -> None:
        self.match_in(DAY)
        create_due_reminders(self.now)
        with (
            patch(
                "seasons.notices.sweep.create_due_reminders",
                side_effect=RuntimeError("bug"),
            ),
            self.assertLogs(level="ERROR"),
        ):
            self.assertEqual(len(run_sweep(self.now)), 1)

    def test_queries_do_not_grow_with_the_number_of_seasons(self) -> None:
        self.match_in(DAY)
        for _ in range(59):
            season = make_season(
                self.league, notifications=self.notifications, status="playoffs"
            )
            a, b = (make_team(season, captain) for captain in self.captains)
            make_match(season, a, b, scheduled_at=self.now + DAY)
        with self.assertNumQueries(4):
            self.assertEqual(create_due_reminders(self.now), 60)
        with self.assertNumQueries(3):
            self.assertEqual(create_due_reminders(self.now + MINUTE), 0)


class ReminderDeliveryTests(ReminderCase):
    def due(self, delta: timedelta = DAY) -> tuple[SeasonMatch, SeasonNotice]:
        match = self.match_in(delta)
        create_due_reminders(self.now)
        return match, SeasonNotice.objects.latest("pk")

    def finish(self, notice: SeasonNotice, status: str, now: datetime) -> None:
        plan = plan_notice(notice.pk, now=now)
        self.assertEqual(plan.action, "send", plan.reason)
        result = DmResult(user_id=1, status=status, from_ledger=True)
        body = FinishBody(
            attempt_token=plan.attempt_token, dm=DmReport(results=[result])
        )
        finish_notice(notice.pk, body, now=now)
        notice.refresh_from_db()

    def test_shortest_lead_is_retried_inside_its_window(self) -> None:
        self.configure(reminder(lead_minutes=[15]))
        _, notice = self.due(15 * MINUTE)
        self.assertEqual(notice.expires_at, self.now + 7.5 * MINUTE)
        self.finish(notice, "failed", self.now)
        self.assertEqual(notice.next_attempt_at, self.now + MINUTE)
        self.assertEqual(run_sweep(self.now + MINUTE), [notice.pk])
        self.finish(notice, "sent", self.now + MINUTE)
        self.assertEqual(notice.status, "done")

    def test_retries_end_after_four_attempts(self) -> None:
        self.assertEqual(REMINDER_RETRY, (1, 2, 4))
        _, notice = self.due()
        now = self.now
        for minutes in REMINDER_RETRY:
            self.finish(notice, "failed", now)
            now += minutes * MINUTE
            self.assertEqual(notice.next_attempt_at, now)
        self.finish(notice, "failed", now)
        self.assertEqual(
            (notice.status, notice.reason, notice.attempts), ("failed", "dm_failed", 4)
        )

    def test_dead_worker_on_the_fourth_attempt_ends_it(self) -> None:
        _, notice = self.due()
        SeasonNotice.objects.filter(pk=notice.pk).update(attempts=4)
        self.assertEqual(
            plan_notice(notice.pk, now=self.now).reason, "attempts_exhausted"
        )

    def test_dropped_when_the_match_is_no_longer_the_same(self) -> None:
        match, notice = self.due()
        other = make_team(self.season, make_org_member(self.org))
        changes: list[tuple[str, Any, dict[str, object], dict[str, object]]] = [
            (
                "rescheduled",
                match,
                {"scheduled_at": self.now + DAY + MINUTE},
                {"scheduled_at": match.scheduled_at},
            ),
            ("replaced team", match, {"team_b": other}, {"team_b": self.b}),
            ("one team", match, {"team_a": None}, {"team_a": self.a}),
            ("withdrawn", self.a, {"status": "withdrawn"}, {"status": "approved"}),
            (
                "season over",
                self.season,
                {"status": "completed"},
                {"status": "playoffs"},
            ),
        ]
        changes += [
            (status, match, {"status": status}, {"status": "scheduled"})
            for status in ("cancelled", "forfeit", "reported", "completed")
        ]
        SeasonMatch.objects.filter(pk=match.pk).update(stage="playoff")
        for name, obj, change, undo in changes:
            with self.subTest(name):
                SeasonNotice.objects.update(status="pending")
                rows = type(obj).objects.filter(pk=obj.pk)
                rows.update(**change)
                plan = plan_notice(notice.pk, now=self.now)
                self.assertEqual((plan.action, plan.reason), ("drop", "fact_changed"))
                rows.update(**undo)
        SeasonNotice.objects.update(status="pending")
        self.sent(notice, self.now)

    def test_dropped_once_the_match_started_or_the_window_closed(self) -> None:
        _, notice = self.due()
        self.assertEqual(plan_notice(notice.pk, now=self.now + HOUR).reason, "expired")
        SeasonNotice.objects.update(status="pending", expires_at=self.now + 2 * DAY)
        self.assertEqual(
            plan_notice(notice.pk, now=self.now + DAY).reason, "fact_changed"
        )

    def test_goes_to_both_rosters_or_only_the_captains(self) -> None:
        _, notice = self.due()
        everyone = [u.pk for u in (*self.captains, *self.players)]
        self.assertCountEqual(self.sent(notice, self.now).user_ids, everyone)
        SeasonNotice.objects.all().delete()
        self.configure(reminder(recipients="captains"))
        _, notice = self.due()
        self.assertCountEqual(
            self.sent(notice, self.now).user_ids, [u.pk for u in self.captains]
        )

    def test_text_names_the_match_and_its_time(self) -> None:
        match, notice = self.due()
        assert match.scheduled_at is not None
        time = f"<t:{int(match.scheduled_at.timestamp())}:F>"
        versus = f"{self.a.name} vs {self.b.name}"
        dm = self.sent(notice, self.now)
        lines = dm.content.splitlines()
        self.assertEqual(lines[0], f"Your match {versus} is coming up.")
        self.assertIn(versus, lines)
        self.assertIn(f"Match time: {time}", lines)
        self.assertEqual(lines[-1], MUTE_FOOTER)
        self.assertIn(f"/seasons/{self.season.pk}/schedule", str(dm.components))
        self.assertEqual(
            (dm.context["match_id"], dm.context["team_id"]), (match.pk, None)
        )

        SeasonNotice.objects.update(status="pending", lease_until=None)
        self.configure(reminder(custom_text="Be early: {match_time}, {round}"))
        opening = self.sent(notice, self.now).content.splitlines()[0]
        self.assertEqual(opening, f"Be early: {time}, Week 1")


class ScheduledCatchUpTests(EmitCase):
    def closed(self, teams: int = 4, **overrides: Any) -> Season:
        season, _ = make_closed_season(
            self.org,
            self.league,
            teams,
            notifications=self.notifications,
            **overrides,
        )
        return season

    def matches(self, season: Season, **lookup: Any) -> list[SeasonMatch]:
        return list(SeasonMatch.objects.filter(season=season, **lookup).order_by("pk"))

    def assert_late(self, matches: list[SeasonMatch], now: datetime) -> None:
        self.assertTrue(matches)
        rows = SeasonNotice.objects.order_by("pk")
        self.assertEqual(
            list(rows.values_list("key", "expires_at")),
            [
                (
                    f"{REMINDER}:{m.pk}:{m.team_a_id}-{m.team_b_id}"
                    f":{stamp(m.scheduled_at)}:late:{stamp(now)}",
                    now + HOUR,
                )
                for m in matches
                if m.scheduled_at is not None
            ],
        )

    def test_season_started_the_evening_before(self) -> None:
        now = round_slot(1) - EVENING_BEFORE
        season = self.closed()
        transition(season, "regular_season", None, now=now)
        self.assert_late(self.matches(season, round=1), now)

    def test_schedule_generated_the_evening_before(self) -> None:
        now = round_slot(1) - EVENING_BEFORE
        season = self.closed()
        Season.objects.filter(pk=season.pk).update(status="regular_season")
        generate(season, None, now=now)
        self.assert_late(self.matches(season, round=1), now)

    def test_swiss_round_made_the_evening_before(self) -> None:
        season = self.closed(5, format="swiss", swiss_rounds=3)
        start_season(season, now=SCHEDULE_START - 3 * DAY)
        self.assertFalse(SeasonNotice.objects.exists())
        complete_round(season, 1)
        now = round_slot(2) - EVENING_BEFORE
        generate_next_swiss_round(season, None, now=now)
        self.assert_late(self.matches(season, round=2, team_b__isnull=False), now)

    def test_bracket_made_the_evening_before(self) -> None:
        season = self.closed(playoff_size=4)
        start_season(season, now=SCHEDULE_START - 3 * DAY)
        for round_n in (1, 2, 3):
            complete_round(season, round_n)
        now = round_slot(4) - EVENING_BEFORE
        transition(season, "playoffs", None, now=now)
        self.assert_late(self.matches(season, stage="playoff", round=1), now)
        plan = plan_notice(
            SeasonNotice.objects.earliest("pk").pk, now=timezone.now() + MINUTE
        )
        self.assertEqual(plan.reason, "expired")

    def test_large_schedule_tries_a_broken_broker_once(self) -> None:
        now = round_slot(1) - EVENING_BEFORE
        season = self.closed(12)
        self.publish.side_effect = OSError("broker")
        with (
            patch("seasons.services.schedule.round_slot", return_value=round_slot(1)),
            self.captureOnCommitCallbacks(execute=True),
        ):
            transition(season, "regular_season", None, now=now)
        self.assertEqual(SeasonNotice.objects.count(), 66)
        self.publish.assert_called_once()


class PlayoffCatchUpTests(ReminderCase):
    def setUp(self) -> None:
        super().setUp()
        Season.objects.filter(pk=self.season.pk).update(
            status="playoffs", playoff_size=4
        )
        self.c, self.d = (
            make_team(self.season, make_org_member(self.org)) for _ in range(2)
        )
        at = self.now + 5 * HOUR
        self.final = make_match(
            self.season, None, None, stage="playoff", round=2, scheduled_at=at
        )
        self.semis = [
            make_match(
                self.season,
                a,
                b,
                stage="playoff",
                position=position,
                best_of=3,
                scheduled_at=self.now - HOUR,
                next_match=self.final,
                next_slot=slot,
            )
            for position, slot, a, b in (
                (1, "a", self.a, self.b),
                (2, "b", self.c, self.d),
            )
        ]

    def win(self, match: SeasonMatch, team: SeasonTeam) -> None:
        games = [{"winner_team_id": team.pk}] * 2
        data = ResultRequest.model_validate({"games": games})
        enter_result(match, self.admin, data, now=self.now)

    def test_pairing_completed_late(self) -> None:
        self.win(self.semis[0], self.a)
        self.assertEqual(self.reminder_keys(), [])
        self.win(self.semis[1], self.c)
        self.assert_late(self.final)
        notice = SeasonNotice.objects.get()
        self.assertEqual(notice.expires_at, self.now + HOUR)
        self.assertIn(self.captains[0].pk, self.sent(notice, timezone.now()).user_ids)

    def test_same_winner_again_reminds_nobody(self) -> None:
        self.win(self.semis[0], self.a)
        self.win(self.semis[1], self.c)
        SeasonNotice.objects.all().delete()
        self.win(self.semis[1], self.c)
        self.assertEqual(self.reminder_keys(), [])

    def test_opponent_who_already_withdrew(self) -> None:
        self.win(self.semis[0], self.a)
        SeasonTeam.objects.filter(pk=self.a.pk).update(status="withdrawn")
        self.win(self.semis[1], self.c)
        self.final.refresh_from_db()
        self.assertEqual(self.final.status, "forfeit")
        self.assertEqual(self.reminder_keys(), [])


class MovedCatchUpTests(ReminderCase):
    def setUp(self) -> None:
        super().setUp()
        self.match = self.match_in(2 * DAY)

    def staff_move(self, delta: timedelta) -> None:
        staff_set_time(self.match, self.admin, self.now + delta, now=self.now)

    def accept(self, delta: timedelta) -> None:
        proposal = propose(self.match, self.captains[0], self.now + delta, now=self.now)
        respond(proposal, self.captains[1], True, now=self.now)

    def test_moved_inside_every_lead(self) -> None:
        moves: dict[str, Callable[[timedelta], None]] = {
            "staff": self.staff_move,
            "accepted": self.accept,
        }
        self.configure(moved_off())
        for name, move in moves.items():
            with self.subTest(name):
                SeasonNotice.objects.all().delete()
                SeasonMatch.objects.update(scheduled_at=self.now + 2 * DAY)
                with self.captureOnCommitCallbacks(execute=True):
                    move(3 * HOUR)
                self.assert_late(self.match)
                notice = SeasonNotice.objects.get(message_key=REMINDER)
                self.publish.assert_called()
                self.assertEqual(NoticeFacts.model_validate(notice.facts).lead, "late")
                self.assertEqual(len(self.sent(notice, timezone.now()).user_ids), 4)

    def test_first_time_inside_every_lead(self) -> None:
        SeasonMatch.objects.update(scheduled_at=None)
        self.staff_move(3 * HOUR)
        self.assert_late(self.match)

    def test_same_time_again_reminds_nobody(self) -> None:
        self.configure(moved_off())
        SeasonMatch.objects.update(scheduled_at=self.now + 3 * HOUR)
        self.staff_move(3 * HOUR)
        self.assertEqual(self.reminder_keys(), [])

    def captains_hear_of_moves(self) -> None:
        self.configure({"key": CHANGED, "recipients": "captains"})

    def staff_moves(self, *deltas: timedelta) -> list[datetime]:
        """One move a minute, each announced before the next."""
        times = []
        for n, delta in enumerate(deltas):
            at = self.now + delta
            staff_set_time(self.match, self.admin, at, now=self.now + n * MINUTE)
            times.append(at)
            for notice in SeasonNotice.objects.filter(status="pending"):
                plan = plan_notice(notice.pk)
                self.assertEqual(plan.action, "send", plan.reason)
            SeasonNotice.objects.update(status="done")
        return times

    def test_moved_back_to_an_earlier_late_time_reminds_again(self) -> None:
        self.captains_hear_of_moves()
        times = self.staff_moves(3 * HOUR, 4 * HOUR, 3 * HOUR)
        rows = SeasonNotice.objects.filter(message_key=REMINDER).order_by("pk")
        facts = [NoticeFacts.model_validate(row.facts) for row in rows]
        self.assertEqual([f.scheduled_at for f in facts], times)

    def test_one_move_is_one_late_reminder(self) -> None:
        self.captains_hear_of_moves()
        self.match.scheduled_at = self.now + 3 * HOUR
        for _ in range(2):
            emit_many(self.season, catch_up_items(self.season, [self.match], self.now))
            self.staff_move(3 * HOUR)
        self.assert_late(self.match)

    def test_moved_back_to_a_time_already_reminded_by_a_lead(self) -> None:
        self.captains_hear_of_moves()
        SeasonMatch.objects.update(scheduled_at=self.now + DAY)
        for status, reminders in (("pending", 2), ("done", 3), ("dropped", 3)):
            with self.subTest(status=status):
                SeasonNotice.objects.all().delete()
                create_due_reminders(self.now)
                self.staff_move(3 * HOUR)
                SeasonNotice.objects.update(status=status)
                self.staff_move(DAY)
                create_due_reminders(self.now)
                self.assertEqual(len(self.reminder_keys()), reminders)

    def test_expires_after_half_the_time_left_up_to_an_hour(self) -> None:
        self.configure(moved_off())
        for left, valid in ((30, 15), (90, 45), (120, 60), (600, 60)):
            with self.subTest(left=left):
                SeasonNotice.objects.all().delete()
                self.staff_move(left * MINUTE)
                self.assertEqual(
                    SeasonNotice.objects.get().expires_at, self.now + valid * MINUTE
                )

    def test_none_when_too_close_or_a_lead_is_still_ahead(self) -> None:
        for leads, delta in (
            ([1440], 29 * MINUTE),
            ([1440, 60], 3 * HOUR),
            ([1440], DAY - 30 * MINUTE),
            ([1440], DAY + MINUTE),
            ([1440], -HOUR),
        ):
            with self.subTest(leads=leads, delta=delta):
                self.configure(moved_off(), reminder(lead_minutes=leads))
                self.staff_move(delta)
                self.assertEqual(self.reminder_keys(), [])

    def test_late_from_the_end_of_the_last_window(self) -> None:
        self.configure(moved_off())
        self.staff_move(DAY - HOUR)
        self.assertEqual(create_due_reminders(self.now), 0)
        self.assert_late(self.match)

    def test_none_while_reminders_are_off_and_none_when_turned_on(self) -> None:
        self.configure(moved_off(), reminder(enabled=False))
        self.staff_move(3 * HOUR)
        self.configure(moved_off())
        self.assertEqual(create_due_reminders(self.now), 0)
        self.assertEqual(self.reminder_keys(), [])

    def test_left_out_when_the_move_itself_reaches_the_same_people(self) -> None:
        for moved, reminded, late in (
            ("roster", "roster", False),
            ("roster", "captains", False),
            ("captains", "captains", False),
            ("captains", "roster", True),
        ):
            with self.subTest(moved=moved, reminded=reminded):
                SeasonNotice.objects.all().delete()
                SeasonMatch.objects.update(scheduled_at=self.now + 2 * DAY)
                self.configure(
                    {"key": CHANGED, "recipients": moved},
                    reminder(recipients=reminded),
                )
                with self.captureOnCommitCallbacks(execute=True) as callbacks:
                    self.staff_move(3 * HOUR)
                self.assertEqual(
                    SeasonNotice.objects.filter(message_key=CHANGED).count(), 1
                )
                self.assertEqual(bool(self.reminder_keys()), late)
                self.assertEqual(len(callbacks), 1)
