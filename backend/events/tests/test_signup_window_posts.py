"""Signup posts show rank windows, the close and late sign-ups (#504)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.test import override_settings
from rest_framework.test import APIClient

from events.constants import EventState, SignupCloseMode
from events.discord.components import build_announcement_components
from events.discord.embeds import (
    LATE_SIGNUP_NOTICES,
    STATE_NOTICES,
    build_announcement_v2,
)
from events.models import Event
from events.schemas import EventTaskSchema
from events.signups.gates import self_serve_offered
from events.tests.base import EventTestCase

NOW = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
OPEN = NOW + timedelta(hours=2)
START = NOW + timedelta(days=1)


def _ts(value: datetime) -> str:
    return f"<t:{int(value.timestamp())}:f>"


@patch("events.discord.embeds.get_event_signups", return_value=[])
class SignupWindowPostTests(EventTestCase):
    def post_event(self, **overrides: Any) -> Event:
        fields: dict[str, Any] = {
            "description": "Weekly inhouse.",
            "scheduled_at": START,
            "signups_open_at": OPEN,
        }
        fields.update(overrides)
        return self.make_event(**fields)

    def description(self, event: Event) -> str:
        return build_announcement_v2(event)["embeds"][0]["description"]

    def test_default_settings_add_nothing(self, _signups: MagicMock) -> None:
        self.assertEqual(self.description(self.post_event()), "Weekly inhouse.")

    def test_rank_windows_and_close_are_listed(self, _signups: MagicMock) -> None:
        event = self.post_event(
            staff_signup_lead_minutes=120,
            contributor_signup_lead_minutes=30,
            signup_deadline_hours=1,
        )
        staff = OPEN - timedelta(minutes=120)
        contributors = OPEN - timedelta(minutes=30)
        self.assertEqual(
            self.description(event),
            f"**Sign-ups open:** Staff {_ts(staff)} · Contributors "
            f"{_ts(contributors)} · Everyone {_ts(OPEN)}\n"
            f"**Sign-ups close:** {_ts(START - timedelta(hours=1))}\n\n"
            "Weekly inhouse.",
        )

    def test_end_mode_without_end_time(self, _signups: MagicMock) -> None:
        event = self.post_event(signup_close_mode=SignupCloseMode.END)
        self.assertEqual(
            self.description(event),
            "**Sign-ups close:** when the event ends\n\nWeekly inhouse.",
        )

    def test_late_states_name_the_waitlist(self, _signups: MagicMock) -> None:
        for state, notice in LATE_SIGNUP_NOTICES.items():
            with self.subTest(state=state):
                event = self.post_event(
                    state=state,
                    signup_close_mode=SignupCloseMode.END,
                    ends_at=START + timedelta(days=30),
                )
                self.assertTrue(self.description(event).startswith(f"**{notice}**"))
                default = self.post_event(state=state)
                self.assertTrue(
                    self.description(default).startswith(f"**{STATE_NOTICES[state]}**")
                )


class SignupWindowButtonTests(EventTestCase):
    def ids(self, event: Event | EventTaskSchema) -> list[str]:
        rows = build_announcement_components(event)
        return [
            str(c["custom_id"]).split(":")[0] for row in rows for c in row["components"]
        ]

    def test_late_states_offer_sign_up_by_close_mode(self) -> None:
        cases = [
            (EventState.ROLL_CALL, SignupCloseMode.ROLL_CALL, False),
            (EventState.ROLL_CALL, SignupCloseMode.START, True),
            (EventState.IN_PROGRESS, SignupCloseMode.START, False),
            (EventState.IN_PROGRESS, SignupCloseMode.END, True),
        ]
        for state, mode, offered in cases:
            with self.subTest(state=state, mode=mode):
                event = self.make_event(
                    state=state,
                    signup_close_mode=mode,
                    scheduled_at=NOW + timedelta(days=365),
                )
                self.assertEqual("event_signup" in self.ids(event), offered)

    def test_buttons_hide_after_the_timed_close(self) -> None:
        event = self.make_event(scheduled_at=START, signup_deadline_hours=2)
        deadline = START - timedelta(hours=2)
        self.assertTrue(self_serve_offered(event, deadline - timedelta(seconds=1)))
        self.assertFalse(self_serve_offered(event, deadline))

    @override_settings(INTERNAL_SERVICE_TOKEN="test-internal-token")
    def test_task_schema_carries_the_window_fields(self) -> None:
        event = self.make_event(
            state=EventState.ROLL_CALL,
            signup_close_mode=SignupCloseMode.START,
            staff_signup_lead_minutes=60,
            signup_deadline_hours=1,
            scheduled_at=NOW + timedelta(days=365),
        )
        resp = APIClient().get(
            f"/api/internal/events/{event.pk}/full/",
            HTTP_X_INTERNAL_TOKEN="test-internal-token",
        )
        schema = EventTaskSchema.model_validate(resp.json())
        self.assertEqual(schema.signup_close_mode, SignupCloseMode.START)
        self.assertEqual(schema.staff_signup_lead_minutes, 60)
        self.assertEqual(schema.signup_deadline_hours, 1)
        self.assertIn("event_signup", self.ids(schema))
