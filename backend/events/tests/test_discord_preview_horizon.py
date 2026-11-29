"""Series previews whose next occurrence lies past the generation window."""

from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_tz
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from events.constants import EventState, RepeatFrequency, SignupAction, SignupStatus
from events.discord.preview import (
    _Ahead,
    _first_new_occurrence,
    _next_occurrence_past_horizon,
    _taken_occurrences,
)
from events.ledger import SignupActor, record_signup_change
from events.models import Event, EventRepeater, EventSignup
from events.tests.test_discord_preview_contexts import _ContextTestCase


class _HorizonTestCase(_ContextTestCase):
    SUNDAY = date(2026, 11, 29)
    NOW = datetime(2026, 11, 29, 15, 0, tzinfo=dt_tz.utc)
    ET = ZoneInfo("America/New_York")

    def setUp(self) -> None:
        self.today_mock: MagicMock = self.enterContext(
            patch("events.discord.preview._today", return_value=self.SUNDAY)
        )
        self.now_mock: MagicMock = self.enterContext(
            patch("django.utils.timezone.now", return_value=self.NOW)
        )
        super().setUp()

    def freeze(self, day: date) -> None:
        self.today_mock.return_value = day
        self.now_mock.return_value = datetime.combine(
            day, time(15, 0), tzinfo=dt_tz.utc
        )

    def weekly(self, **overrides: Any) -> EventRepeater:
        fields: dict[str, Any] = {
            "organization": self.org,
            "name": "Wednesday Series",
            "frequency": RepeatFrequency.WEEKLY,
            "day_of_week": 3,
            "time_of_day": time(20, 0),
            "timezone": "America/New_York",
            "generate_days_ahead": 1,
            "starts_at": date(2026, 1, 7),
            "ends_at": date(2027, 7, 30),
            "discord_create_event": True,
            "discord_sync_signups": True,
            "created_by": self.admin,
        }
        fields.update(overrides)
        return EventRepeater.objects.create(**fields)

    def at(self, day: date) -> datetime:
        return datetime.combine(day, time(20, 0), tzinfo=self.ET)

    def row(
        self,
        repeater: EventRepeater,
        day: date,
        state: str = EventState.UPCOMING,
        **kw: Any,
    ) -> Event:
        return self.make_event(
            event_repeater=repeater, scheduled_at=self.at(day), state=state, **kw
        )

    def ledger(self, event: Event) -> None:
        user = self.make_user()
        signup = EventSignup.objects.create(
            event=event, user=user, status=SignupStatus.APPROVED
        )
        record_signup_change(
            event=event,
            subject=user,
            actor=SignupActor.system(),
            action=SignupAction.SIGNED_UP,
            signup=signup,
        )


DEC2 = date(2026, 12, 2)
DEC9 = date(2026, 12, 9)
DEC16 = date(2026, 12, 16)


class TakenOccurrencesTest(_HorizonTestCase):
    def rows(self, repeater: EventRepeater) -> Event:
        dec2 = self.row(repeater, DEC2)
        self.row(repeater, DEC9, state=EventState.SIGNUPS_OPEN)
        self.row(repeater, DEC16, is_off_schedule=True)
        return dec2

    def test_no_realign_counts_every_row(self) -> None:
        r = self.weekly()
        self.rows(r)
        self.assertEqual(
            _taken_occurrences(r, None),
            ({self.at(DEC2), self.at(DEC9), self.at(DEC16)}, {}),
        )

    def test_realign_drops_doomed_upcoming(self) -> None:
        r = self.weekly()
        self.rows(r)
        self.assertEqual(
            _taken_occurrences(r, set()), ({self.at(DEC9), self.at(DEC16)}, {})
        )

    def test_realign_keeps_ledger_row_as_survivor(self) -> None:
        r = self.weekly()
        dec2 = self.rows(r)
        self.ledger(dec2)
        self.assertEqual(
            _taken_occurrences(r, set()),
            ({self.at(DEC9), self.at(DEC16)}, {self.at(DEC2): dec2.pk}),
        )

    def test_realign_kept_row_stays_taken(self) -> None:
        r = self.weekly()
        self.rows(r)
        taken, survivors = _taken_occurrences(r, {self.at(DEC2)})
        self.assertIn(self.at(DEC2), taken)
        self.assertEqual(survivors, {})

    def test_unsaved_repeater_is_empty(self) -> None:
        with self.assertNumQueries(0):
            self.assertEqual(
                _taken_occurrences(EventRepeater(organization=self.org), None),
                (set(), {}),
            )

    def test_no_realign_is_one_query(self) -> None:
        r = self.weekly()
        self.rows(r)
        with self.assertNumQueries(1):
            _taken_occurrences(r, None)

    def test_realign_is_one_query(self) -> None:
        r = self.weekly()
        self.ledger(self.rows(r))
        with self.assertNumQueries(1):
            _taken_occurrences(r, set())


UTC = dt_tz.utc


class LookaheadTest(_HorizonTestCase):
    def daily_fully_taken(self, **overrides: Any) -> EventRepeater:
        fields: dict[str, Any] = {
            "frequency": RepeatFrequency.DAILY,
            "day_of_week": None,
            "generate_days_ahead": 0,
            "timezone": "UTC",
            "ends_at": None,
        }
        fields.update(overrides)
        r = self.weekly(**fields)
        for offset in range(6):
            self.make_event(
                event_repeater=r,
                scheduled_at=datetime.combine(
                    self.SUNDAY + timedelta(days=offset), time(20, 0), tzinfo=UTC
                ),
                state=EventState.SIGNUPS_OPEN,
            )
        return r

    def test_weekly_outside_window(self) -> None:
        r = self.weekly()
        self.assertEqual(
            _next_occurrence_past_horizon(r, self.SUNDAY, None),
            _Ahead(self.at(DEC2), date(2026, 12, 1), None),
        )

    def test_ends_before_next_occurrence(self) -> None:
        r = self.weekly(ends_at=date(2026, 12, 1))
        self.assertEqual(_next_occurrence_past_horizon(r, self.SUNDAY, None), "ended")

    def test_ends_on_occurrence_day_is_inclusive(self) -> None:
        r = self.weekly(ends_at=DEC2)
        ahead = _next_occurrence_past_horizon(r, self.SUNDAY, None)
        assert isinstance(ahead, _Ahead)
        self.assertEqual(ahead.occurrence, self.at(DEC2))

    def test_fully_taken_before_end_is_ended(self) -> None:
        r = self.weekly(ends_at=date(2026, 12, 10))
        self.row(r, DEC2, state=EventState.SIGNUPS_OPEN)
        self.row(r, DEC9, state=EventState.SIGNUPS_OPEN)
        with self.assertNumQueries(1):
            result = _next_occurrence_past_horizon(r, self.SUNDAY, None)
        self.assertEqual(result, "ended")

    @patch("events.discord.preview.SERIES_LOOKAHEAD_DAYS", 3)
    def test_open_ended_fully_taken_returns_none(self) -> None:
        r = self.daily_fully_taken()
        with self.assertNumQueries(1):
            result = _next_occurrence_past_horizon(r, self.SUNDAY, None)
        self.assertIsNone(result)

    @patch("events.discord.preview.SERIES_LOOKAHEAD_DAYS", 3)
    def test_fully_taken_ends_on_last_day_is_ended(self) -> None:
        last_day = self.SUNDAY + timedelta(days=3)
        r = self.daily_fully_taken(ends_at=last_day)
        self.assertEqual(_next_occurrence_past_horizon(r, self.SUNDAY, None), "ended")

    @patch("events.discord.preview.SERIES_LOOKAHEAD_DAYS", 3)
    def test_fully_taken_ends_after_last_day_is_none(self) -> None:
        last_day = self.SUNDAY + timedelta(days=3)
        r = self.daily_fully_taken(ends_at=last_day + timedelta(days=1))
        self.assertIsNone(_next_occurrence_past_horizon(r, self.SUNDAY, None))

    def test_starts_after_horizon(self) -> None:
        starts_at = self.SUNDAY + timedelta(days=90)
        r = EventRepeater(
            organization=self.org,
            frequency=RepeatFrequency.WEEKLY,
            day_of_week=3,
            time_of_day=time(20, 0),
            timezone="America/New_York",
            generate_days_ahead=1,
            starts_at=starts_at,
        )
        wednesday = starts_at + timedelta(days=(2 - starts_at.weekday()) % 7)
        ahead = _next_occurrence_past_horizon(r, self.SUNDAY, None)
        self.assertEqual(
            ahead, _Ahead(self.at(wednesday), wednesday - timedelta(days=1), None)
        )

    def test_monthly_next_month(self) -> None:
        r = self.weekly(
            frequency=RepeatFrequency.MONTHLY,
            day_of_week=None,
            starts_at=date(2026, 1, 15),
        )
        self.assertEqual(
            _next_occurrence_past_horizon(r, self.SUNDAY, None),
            _Ahead(self.at(date(2026, 12, 15)), date(2026, 12, 14), None),
        )

    def test_daily_gda0_today_taken(self) -> None:
        r = self.weekly(
            frequency=RepeatFrequency.DAILY, day_of_week=None, generate_days_ahead=0
        )
        self.row(r, self.SUNDAY)
        self.assertIsNone(_first_new_occurrence(r, self.SUNDAY))
        self.assertEqual(
            _next_occurrence_past_horizon(r, self.SUNDAY, None),
            _Ahead(self.at(date(2026, 11, 30)), date(2026, 11, 30), None),
        )

    def test_realign_survivor_returned(self) -> None:
        r = self.weekly()
        dec2 = self.row(r, DEC2)
        self.ledger(dec2)
        ahead = _next_occurrence_past_horizon(r, self.SUNDAY, set())
        assert isinstance(ahead, _Ahead)
        self.assertEqual(ahead.occurrence, self.at(DEC2))
        self.assertEqual(ahead.survivor_pk, dec2.pk)

    def test_realign_doomed_row_not_taken(self) -> None:
        r = self.weekly()
        self.row(r, DEC2)
        self.assertEqual(
            _next_occurrence_past_horizon(r, self.SUNDAY, set()),
            _Ahead(self.at(DEC2), date(2026, 12, 1), None),
        )
