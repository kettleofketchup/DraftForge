from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from seasons.engine.slots import default_slot, next_weekly_slot_after

NY = "America/New_York"
SUNDAY = 0
SATURDAY = 6


def _ny(*args: int) -> datetime:
    return datetime(*args, tzinfo=ZoneInfo(NY))


class DefaultSlotTest(SimpleTestCase):
    def test_ny_start_sunday_2100_slot_sunday_1900_goes_next_week(self) -> None:
        start = _ny(2027, 1, 3, 21, 0)
        slot = default_slot(start, 1, SUNDAY, time(19, 0), NY)
        self.assertEqual(slot, datetime(2027, 1, 11, 0, 0, tzinfo=UTC))
        self.assertEqual(slot.tzinfo, UTC)

    def test_ny_start_sunday_1800_same_sunday(self) -> None:
        start = _ny(2027, 1, 3, 18, 0)
        slot = default_slot(start, 1, SUNDAY, time(19, 0), NY)
        self.assertEqual(slot, datetime(2027, 1, 4, 0, 0, tzinfo=UTC))

    def test_start_exactly_at_slot_is_that_slot(self) -> None:
        start = _ny(2027, 1, 3, 19, 0)
        slot = default_slot(start, 1, SUNDAY, time(19, 0), NY)
        self.assertEqual(slot, start.astimezone(UTC))

    def test_utc_plus_start_local_date_ahead_of_utc(self) -> None:
        start = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)
        tz = "Pacific/Auckland"
        self.assertEqual(start.astimezone(ZoneInfo(tz)).strftime("%A"), "Sunday")
        sunday = default_slot(start, 1, SUNDAY, time(19, 0), tz)
        self.assertEqual(sunday, datetime(2027, 1, 3, 6, 0, tzinfo=UTC))
        saturday = default_slot(start, 1, SATURDAY, time(19, 0), tz)
        self.assertEqual(saturday, datetime(2027, 1, 9, 6, 0, tzinfo=UTC))

    def test_round_k_is_seven_days_later(self) -> None:
        start = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
        first = default_slot(start, 1, SUNDAY, time(19, 0), "UTC")
        self.assertEqual(first, datetime(2027, 1, 3, 19, 0, tzinfo=UTC))
        for k in range(1, 10):
            self.assertEqual(
                default_slot(start, k, SUNDAY, time(19, 0), "UTC"),
                first + timedelta(days=7 * (k - 1)),
            )

    def test_dst_spring_gap_and_fall_overlap_new_york(self) -> None:
        spring_start = _ny(2027, 3, 7, 0, 0)
        spring = [
            default_slot(spring_start, k, SUNDAY, time(2, 30), NY) for k in (1, 2, 3)
        ]
        self.assertEqual(
            spring,
            [
                datetime(2027, 3, 7, 7, 30, tzinfo=UTC),
                datetime(2027, 3, 14, 7, 30, tzinfo=UTC),
                datetime(2027, 3, 21, 6, 30, tzinfo=UTC),
            ],
        )
        fall_start = _ny(2027, 10, 31, 0, 0)
        fall = [default_slot(fall_start, k, SUNDAY, time(1, 30), NY) for k in (1, 2, 3)]
        self.assertEqual(
            fall,
            [
                datetime(2027, 10, 31, 5, 30, tzinfo=UTC),
                datetime(2027, 11, 7, 5, 30, tzinfo=UTC),
                datetime(2027, 11, 14, 6, 30, tzinfo=UTC),
            ],
        )

    def test_next_weekly_slot_after_same_rule(self) -> None:
        late = _ny(2027, 1, 3, 21, 0)
        self.assertEqual(
            next_weekly_slot_after(late, SUNDAY, time(19, 0), NY),
            datetime(2027, 1, 11, 0, 0, tzinfo=UTC),
        )
        early = _ny(2027, 1, 3, 18, 0)
        self.assertEqual(
            next_weekly_slot_after(early, SUNDAY, time(19, 0), NY),
            datetime(2027, 1, 4, 0, 0, tzinfo=UTC),
        )
        for now in (late, early, _ny(2027, 3, 13, 12, 0)):
            self.assertEqual(
                next_weekly_slot_after(now, SUNDAY, time(19, 0), NY),
                default_slot(now, 1, SUNDAY, time(19, 0), NY),
            )

    def test_invalid_tz_falls_back_utc(self) -> None:
        start = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
        for bad in ("Not/AZone", "", "../etc/passwd"):
            self.assertEqual(
                default_slot(start, 2, SUNDAY, time(19, 0), bad),
                default_slot(start, 2, SUNDAY, time(19, 0), "UTC"),
            )
            self.assertEqual(
                next_weekly_slot_after(start, SUNDAY, time(19, 0), bad),
                next_weekly_slot_after(start, SUNDAY, time(19, 0), "UTC"),
            )

    def test_rejects_naive_start_bad_round_and_weekday(self) -> None:
        with self.assertRaises(ValueError):
            default_slot(datetime(2027, 1, 1), 1, SUNDAY, time(19, 0), "UTC")
        start = datetime(2027, 1, 1, tzinfo=UTC)
        with self.assertRaises(ValueError):
            default_slot(start, 0, SUNDAY, time(19, 0), "UTC")
        with self.assertRaises(ValueError):
            default_slot(start, 1, 7, time(19, 0), "UTC")
