from datetime import date, datetime, time, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from events.constants import RepeatFrequency
from events.models import EventRepeater
from events.services import _get_next_occurrences, generate_events_for_repeater
from events.tests.base import EventTestCase


class BiweeklyOccurrenceTests(SimpleTestCase):
    def repeater(self, **overrides: object) -> EventRepeater:
        fields: dict[str, object] = {
            "frequency": RepeatFrequency.EVERY_TWO_WEEKS,
            "starts_at": date(2026, 12, 2),
            "day_of_week": 3,
            "time_of_day": time(19),
            "timezone": "UTC",
        }
        fields.update(overrides)
        return EventRepeater(**fields)

    def test_off_week_window_is_empty(self) -> None:
        self.assertEqual(
            _get_next_occurrences(
                self.repeater(), date(2026, 12, 9), date(2026, 12, 10)
            ),
            [],
        )

    def test_windows_select_the_same_anchored_dates(self) -> None:
        repeater = self.repeater()
        windows = [
            (date(2026, 11, 1), date(2026, 12, 30), [2, 16, 30]),
            (date(2026, 12, 3), date(2026, 12, 30), [16, 30]),
            (date(2026, 12, 16), date(2026, 12, 16), [16]),
            (date(2026, 12, 17), date(2026, 12, 29), []),
            (date(2026, 12, 31), date(2026, 12, 30), []),
        ]
        for start, end, expected_days in windows:
            with self.subTest(start=start, end=end):
                actual = _get_next_occurrences(repeater, start, end)
                self.assertEqual(
                    [dt.date() for dt in actual],
                    [date(2026, 12, day) for day in expected_days],
                )

    def test_anchor_is_first_target_weekday_after_start(self) -> None:
        repeater = self.repeater(starts_at=date(2026, 12, 3))
        actual = _get_next_occurrences(repeater, date(2026, 12, 10), date(2027, 1, 7))
        self.assertEqual(
            [dt.date() for dt in actual], [date(2026, 12, 23), date(2027, 1, 6)]
        )

    def test_end_date_is_inclusive_without_changing_phase(self) -> None:
        for end, expected in [
            (date(2026, 12, 15), []),
            (date(2026, 12, 16), [date(2026, 12, 16)]),
            (date(2026, 12, 23), [date(2026, 12, 16)]),
        ]:
            with self.subTest(end=end):
                actual = _get_next_occurrences(
                    self.repeater(ends_at=end), date(2026, 12, 9), date(2027, 1, 1)
                )
                self.assertEqual([dt.date() for dt in actual], expected)

    def test_dst_preserves_local_time_and_calendar_phase(self) -> None:
        for start, query, expected in [
            (
                date(2026, 3, 1),
                date(2026, 3, 8),
                [(date(2026, 3, 15), -4), (date(2026, 3, 29), -4)],
            ),
            (
                date(2026, 10, 25),
                date(2026, 11, 1),
                [(date(2026, 11, 8), -5), (date(2026, 11, 22), -5)],
            ),
        ]:
            with self.subTest(start=start):
                repeater = self.repeater(
                    starts_at=start, day_of_week=0, timezone="America/New_York"
                )
                actual = _get_next_occurrences(
                    repeater, query, query + timedelta(days=22)
                )
                self.assertEqual(
                    [(dt.date(), dt.time(), dt.utcoffset()) for dt in actual],
                    [
                        (day, time(19), timedelta(hours=offset))
                        for day, offset in expected
                    ],
                )

    def test_weekly_still_includes_the_intervening_week(self) -> None:
        actual = _get_next_occurrences(
            self.repeater(frequency=RepeatFrequency.WEEKLY),
            date(2026, 12, 9),
            date(2026, 12, 16),
        )
        self.assertEqual(
            [dt.date() for dt in actual], [date(2026, 12, 9), date(2026, 12, 16)]
        )


class BiweeklyGenerationTests(EventTestCase):
    def test_daily_runs_with_one_day_horizon_keep_fortnight_phase(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            created_by=self.admin,
            name="Fortnightly",
            frequency=RepeatFrequency.EVERY_TWO_WEEKS,
            starts_at=date(2026, 12, 2),
            ends_at=date(2026, 12, 30),
            day_of_week=3,
            time_of_day=time(19),
            timezone="UTC",
            generate_days_ahead=1,
            is_active=True,
        )
        generated: list[datetime] = []
        for offset in range(31):
            with patch(
                "events.services._today",
                return_value=date(2026, 12, 1) + timedelta(days=offset),
            ):
                generated.extend(
                    e.scheduled_at for e in generate_events_for_repeater(repeater)
                )
        self.assertEqual(
            generated,
            [
                datetime(2026, 12, day, 19, tzinfo=ZoneInfo("UTC"))
                for day in (2, 16, 30)
            ],
        )
        self.assertEqual(repeater.events.count(), 3)
