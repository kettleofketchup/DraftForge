"""Series previews whose next occurrence lies past the generation window."""

from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_tz
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from django.db import connection
from django.test.utils import CaptureQueriesContext
from structlog.testing import capture_logs

from events.constants import EventState, RepeatFrequency, SignupAction, SignupStatus
from events.discord import preview as preview_module
from events.discord.preview import (
    PreviewInputError,
    _Ahead,
    _existing_series_source,
    _first_new_occurrence,
    _next_occurrence_past_horizon,
    _taken_occurrences,
)
from events.discord.preview_schema import NewRepeaterContext, PreviewKind
from events.models import Event, EventRepeater, EventSignup
from events.repeater import generate_events_for_repeater, sync_future_events
from events.signups.ledger import SignupActor, record_signup_change
from events.tests.test_discord_preview import ALL_KINDS
from events.tests.test_discord_preview_contexts import (
    _ContextTestCase,
    _SideEffectGuards,
)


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
                    self.SUNDAY + timedelta(days=offset), time(20, 0), tzinfo=dt_tz.utc
                ),
                state=EventState.SIGNUPS_OPEN,
            )
        return r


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


class LookaheadTest(_HorizonTestCase):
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

    def test_far_future_start_skips_empty_days(self) -> None:
        starts_at = date(3000, 1, 1)
        r = self.weekly(starts_at=starts_at, ends_at=None)
        with patch(
            "events.discord.preview._get_next_occurrences",
            wraps=preview_module._get_next_occurrences,
        ) as scan:
            ahead = _next_occurrence_past_horizon(r, self.SUNDAY, None)
        assert isinstance(ahead, _Ahead)
        self.assertGreaterEqual(ahead.occurrence.date(), starts_at)
        self.assertLessEqual(scan.call_count, 8)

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


NOTE = "next_event_not_generated_yet"
NO_FREE = "discord_preview_no_free_occurrence"


class SeriesHorizonPreviewTest(_SideEffectGuards, _HorizonTestCase):
    def new_series_values(self) -> dict[str, Any]:
        return {
            "name": "New Wednesday Series",
            "frequency": RepeatFrequency.WEEKLY,
            "day_of_week": 3,
            "time_of_day": "20:00",
            "timezone": "America/New_York",
            "generate_days_ahead": 1,
            "starts_at": "2026-11-01",
            "discord_create_event": True,
        }

    def test_weekly_outside_window_previews_next_event(self) -> None:
        r = self.weekly()
        count = Event.objects.count()
        kinds: tuple[PreviewKind, ...] = ("scheduled_event", "scheduled_event_sync")
        for kind in kinds:
            with self.subTest(kind=kind):
                response = self.pv(kind, self.series_ctx(r))
                self.assertEqual(response.status, "ok")
                self.assertEqual(response.missing, [])
                self.assertFalse(response.saved)
                self.assertIn(NOTE, response.notes)
                self.assertNotIn("unsaved_links", response.notes)
                args = response.note_args
                self.assertEqual(
                    datetime.fromisoformat(args["next_occurrence_at"]), self.at(DEC2)
                )
                self.assertEqual(args["generates_on"], "2026-12-01")
                self.assertEqual(args["generate_days_ahead"], "1")
                self.assertEqual(
                    datetime.fromisoformat(
                        response.scheduled_event.scheduled_start_time
                    ),
                    self.at(DEC2),
                )
                if kind == "scheduled_event":
                    self.assertTrue(response.gate.would_send)
                else:
                    self.assertEqual(response.gate.reasons, ["no_scheduled_event_yet"])
        self.assertEqual(Event.objects.count(), count)

    def test_every_kind_previews_beyond_horizon(self) -> None:
        r = self.weekly()
        for kind in ALL_KINDS:
            with self.subTest(kind=kind):
                response = self.pv(kind, self.series_ctx(r))
                self.assertEqual(response.status, "ok")
                self.assertIn(NOTE, response.notes)

    def test_ends_before_next_occurrence_gate(self) -> None:
        r = self.weekly(ends_at=date(2026, 12, 1))
        response = self.pv("scheduled_event", self.series_ctx(r))
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.gate.reasons, ["series_ended"])
        self.assertEqual(response.missing, [])

    def test_fully_taken_before_end_no_warning(self) -> None:
        r = self.weekly(ends_at=date(2026, 12, 10))
        self.row(r, DEC2, state=EventState.SIGNUPS_OPEN)
        self.row(r, DEC9, state=EventState.SIGNUPS_OPEN)
        with capture_logs() as logs:
            response = self.pv("scheduled_event", self.series_ctx(r))
        self.assertEqual(response.gate.reasons, ["series_ended"])
        self.assertEqual([e for e in logs if e["event"] == NO_FREE], [])

    @patch("events.discord.preview.SERIES_LOOKAHEAD_DAYS", 3)
    def test_open_ended_fully_taken_gate_and_warning(self) -> None:
        r = self.daily_fully_taken()
        with capture_logs() as logs:
            response = self.pv("scheduled_event", self.series_ctx(r))
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.gate.reasons, ["series_ended"])
        warnings = [e for e in logs if e["event"] == NO_FREE]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["log_level"], "warning")
        self.assertEqual(warnings[0]["system"], "events")
        self.assertEqual(warnings[0]["subsystem"], "discord_preview")
        self.assertEqual(warnings[0]["repeater_id"], r.pk)

    def test_incomplete_schedule_still_needs_schedule(self) -> None:
        saved = self.pv(
            "scheduled_event", self.series_ctx(self.weekly()), {"day_of_week": None}
        )
        self.assertEqual(saved.missing, ["schedule"])
        values = self.new_series_values()
        del values["day_of_week"]
        new = self.pv("scheduled_event", self.new_repeater(), values)
        self.assertEqual(new.missing, ["schedule"])

    def test_new_series_starting_near_date_max_is_input_error(self) -> None:
        values = self.new_series_values()
        values["starts_at"] = "9999-06-01"
        with self.assertRaises(PreviewInputError):
            self.pv("scheduled_event", self.new_repeater(), values)

    def test_new_series_previews_beyond_horizon(self) -> None:
        counts = (EventRepeater.objects.count(), Event.objects.count())
        context: NewRepeaterContext = self.new_repeater()
        response = self.pv("scheduled_event", context, self.new_series_values())
        self.assertEqual(response.status, "ok")
        self.assertIn(NOTE, response.notes)
        self.assertEqual(
            datetime.fromisoformat(response.scheduled_event.scheduled_start_time),
            self.at(DEC2),
        )
        reminder = self.pv("signup_reminder", context, self.new_series_values())
        self.assertIn(NOTE, reminder.notes)
        self.assertNotIn("not_a_series", reminder.gate.reasons)
        self.assertEqual((EventRepeater.objects.count(), Event.objects.count()), counts)

    def test_beyond_horizon_no_side_effects(self) -> None:
        r = self.weekly()
        contexts: list[tuple[Any, dict[str, Any]]] = [
            (self.series_ctx(r), {}),
            (self.series_ctx(r), {"time_of_day": "21:00"}),
            (self.new_repeater(), self.new_series_values()),
        ]
        before = self._snapshot()
        for context, values in contexts:
            for kind in ALL_KINDS:
                with self.subTest(context=context.type, values=values, kind=kind):
                    with (
                        self._guards() as spy,
                        CaptureQueriesContext(connection) as ctx,
                    ):
                        response = self.pv(kind, context, values)
                    self.assertEqual(response.status, "ok")
                    self.assertIn(NOTE, response.notes)
                    self.assertEqual(spy.call_count, 0)
                    self.assertEqual(self._writes(ctx), [])
        self.assertEqual(self._snapshot(), before)


class SeriesHorizonRealignTest(_HorizonTestCase):
    def start(self, response: Any) -> datetime:
        return datetime.fromisoformat(response.scheduled_event.scheduled_start_time)

    def test_realign_time_change_previews_next_match(self) -> None:
        r = self.weekly()
        response = self.pv(
            "scheduled_event", self.series_ctx(r), {"time_of_day": "21:00"}
        )
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.missing, [])
        self.assertIn(NOTE, response.notes)
        self.assertEqual(
            self.start(response), datetime.combine(DEC2, time(21, 0), tzinfo=self.ET)
        )

    def test_window_slot_open_previews_following_week(self) -> None:
        self.freeze(date(2026, 12, 1))
        r = self.weekly()
        self.row(r, DEC2, state=EventState.SIGNUPS_OPEN)
        response = self.pv("scheduled_event", self.series_ctx(r))
        self.assertEqual(response.status, "ok")
        self.assertEqual(self.start(response), self.at(DEC9))
        self.assertIn(NOTE, response.notes)
        self.assertIn("next_event_already_open_not_updated", response.notes)
        args = response.note_args
        self.assertEqual(args["generates_on"], "2026-12-08")
        self.assertEqual(datetime.fromisoformat(args["scheduled_at"]), self.at(DEC2))
        self.assertEqual(
            datetime.fromisoformat(args["next_occurrence_at"]), self.at(DEC9)
        )

    def test_realign_tears_down_row_at_next_slot(self) -> None:
        r = self.weekly(is_active=False)
        self.row(r, DEC2)
        response = self.pv("scheduled_event", self.series_ctx(r), {"is_active": True})
        self.assertEqual(response.status, "ok")
        self.assertFalse(response.saved)
        self.assertIn(NOTE, response.notes)
        self.assertEqual(self.start(response), self.at(DEC2))
        self.assertEqual(response.note_args["generates_on"], "2026-12-01")

    def test_realign_keeps_ledger_row(self) -> None:
        r = self.weekly(is_active=False)
        self.ledger(self.row(r, DEC2))
        response = self.pv("scheduled_event", self.series_ctx(r), {"is_active": True})
        self.assertEqual(response.status, "ok")
        self.assertTrue(response.saved)
        self.assertNotIn(NOTE, response.notes)
        self.assertEqual(self.start(response), self.at(DEC2))


class GeneratorParityTest(_HorizonTestCase):
    def setUp(self) -> None:
        super().setUp()
        for target in (
            "events.repeater.notify_create_discord_event",
            "events.repeater.notify_new_event",
            "events.event_lifecycle.delete_discord_scheduled_event",
        ):
            self.enterContext(patch(target))

    def generate_on(self, repeater: EventRepeater, day: date) -> list[Event]:
        with patch("events.repeater._today", return_value=day):
            return generate_events_for_repeater(repeater)

    def assert_generator_parity(
        self, repeater: EventRepeater, args: dict[str, str]
    ) -> None:
        occurrence = datetime.fromisoformat(args["next_occurrence_at"])
        generates_on = date.fromisoformat(args["generates_on"])
        self.generate_on(repeater, generates_on - timedelta(days=1))
        self.assertFalse(
            Event.objects.nocache()
            .filter(event_repeater=repeater, scheduled_at=occurrence)
            .exists()
        )
        created = self.generate_on(repeater, generates_on)
        self.assertEqual([e.scheduled_at for e in created], [occurrence])

    def preview_args(self, repeater: EventRepeater) -> dict[str, str]:
        response = self.pv("scheduled_event", self.series_ctx(repeater))
        self.assertIn(NOTE, response.notes)
        self.assertEqual(
            datetime.fromisoformat(response.scheduled_event.scheduled_start_time),
            datetime.fromisoformat(response.note_args["next_occurrence_at"]),
        )
        return response.note_args

    def test_weekly_preview_matches_generator(self) -> None:
        r = self.weekly()
        args = self.preview_args(r)
        self.assertEqual(args["generates_on"], "2026-12-01")
        self.assert_generator_parity(r, args)

    def test_biweekly_preview_matches_generator(self) -> None:
        self.freeze(date(2026, 12, 1))
        r = self.weekly(frequency=RepeatFrequency.EVERY_TWO_WEEKS)
        self.row(r, DEC2, state=EventState.SIGNUPS_OPEN)
        self.assert_generator_parity(r, self.preview_args(r))

    def test_realign_preview_matches_sync(self) -> None:
        for with_ledger in (False, True):
            with self.subTest(with_ledger=with_ledger):
                r = self.weekly(is_active=False, name=f"Realign {with_ledger}")
                row = self.row(r, DEC2)
                if with_ledger:
                    self.ledger(row)
                with patch(
                    "events.discord.preview._existing_series_source",
                    wraps=_existing_series_source,
                ) as spy:
                    response = self.pv(
                        "scheduled_event", self.series_ctx(r), {"is_active": True}
                    )
                self.assertEqual(response.status, "ok")
                r.is_active = True
                r.save()
                with patch("events.repeater._today", return_value=self.SUNDAY):
                    sync_future_events(r, realign_schedule=True)
                survivors = list(
                    Event.objects.nocache()
                    .filter(event_repeater=r)
                    .values_list("pk", flat=True)
                )
                if with_ledger:
                    self.assertTrue(response.saved)
                    self.assertEqual(spy.call_args.args[1].pk, row.pk)
                    self.assertEqual(survivors, [row.pk])
                else:
                    self.assertFalse(response.saved)
                    spy.assert_not_called()
                    self.assertEqual(survivors, [])
                    self.assert_generator_parity(r, response.note_args)


class RealignSurvivorParityTest(_HorizonTestCase):
    def setUp(self) -> None:
        super().setUp()
        for target in (
            "events.repeater.notify_create_discord_event",
            "events.repeater.notify_new_event",
            "events.event_lifecycle.delete_discord_scheduled_event",
        ):
            self.enterContext(patch(target))

    def preview_then_save(
        self, repeater: EventRepeater, values: dict[str, Any]
    ) -> tuple[Any, int | None, Event]:
        with patch(
            "events.discord.preview._existing_series_source",
            wraps=_existing_series_source,
        ) as spy:
            response = self.pv("scheduled_event", self.series_ctx(repeater), values)
        self.assertEqual(response.status, "ok")
        previewed_pk = spy.call_args.args[1].pk if spy.called else None
        for attr, value in values.items():
            setattr(repeater, attr, value)
        repeater.save()
        with patch("events.repeater._today", return_value=self.SUNDAY):
            sync_future_events(repeater, realign_schedule=True)
        earliest = (
            Event.objects.nocache()
            .filter(event_repeater=repeater, state=EventState.UPCOMING)
            .exclude(is_off_schedule=True)
            .order_by("scheduled_at")
            .first()
        )
        assert earliest is not None
        self.assertEqual(
            datetime.fromisoformat(response.scheduled_event.scheduled_start_time),
            earliest.scheduled_at,
        )
        return response, previewed_pk, earliest

    def test_survivor_inside_window_is_previewed(self) -> None:
        r = self.weekly(generate_days_ahead=7)
        dec2 = self.row(r, DEC2)
        self.ledger(dec2)
        self.ledger(self.row(r, date(2026, 12, 1), is_off_schedule=True))
        response, pk, earliest = self.preview_then_save(
            r, {"day_of_week": 5, "name": "Moved Series"}
        )
        self.assertTrue(response.saved)
        self.assertEqual(pk, dec2.pk)
        self.assertEqual(earliest.pk, dec2.pk)
        self.assertEqual(response.scheduled_event.name, "Moved Series")
        self.assertEqual(earliest.name, "Moved Series")

    def test_survivor_past_window_is_previewed(self) -> None:
        r = self.weekly()
        dec2 = self.row(r, DEC2)
        self.ledger(dec2)
        response, pk, earliest = self.preview_then_save(r, {"day_of_week": 5})
        self.assertTrue(response.saved)
        self.assertNotIn(NOTE, response.notes)
        self.assertEqual(pk, dec2.pk)
        self.assertEqual(earliest.pk, dec2.pk)

    def test_doomed_row_without_ledger_is_skipped(self) -> None:
        r = self.weekly(generate_days_ahead=7)
        self.row(r, DEC2)
        response, pk, earliest = self.preview_then_save(r, {"day_of_week": 5})
        self.assertFalse(response.saved)
        self.assertIsNone(pk)
        self.assertEqual(earliest.scheduled_at, self.at(date(2026, 12, 4)))

    def test_earlier_new_occurrence_beats_survivor(self) -> None:
        r = self.weekly(generate_days_ahead=7)
        self.ledger(self.row(r, DEC2))
        response, pk, earliest = self.preview_then_save(r, {"day_of_week": 1})
        self.assertFalse(response.saved)
        self.assertIsNone(pk)
        self.assertEqual(earliest.scheduled_at, self.at(date(2026, 11, 30)))

    def test_paused_series_keeps_old_rows(self) -> None:
        r = self.weekly(generate_days_ahead=7, is_active=False)
        dec2 = self.row(r, DEC2)
        response, pk, earliest = self.preview_then_save(r, {"day_of_week": 5})
        self.assertTrue(response.saved)
        self.assertEqual(pk, dec2.pk)
        self.assertEqual(earliest.pk, dec2.pk)
