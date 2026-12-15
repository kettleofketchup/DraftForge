"""Sign-up window times per rank and the sign-up close; pure, no model imports."""

from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import Protocol

from events.constants import EventState, SignupCloseMode, SignupRank

FIRST_OPEN_INPUTS: frozenset[str] = frozenset(
    {"signups_open_at", "staff_signup_lead_minutes", "contributor_signup_lead_minutes"}
)

_ACCEPTING_STATES: dict[str, frozenset[str]] = {
    SignupCloseMode.ROLL_CALL: frozenset({EventState.SIGNUPS_OPEN}),
    SignupCloseMode.START: frozenset({EventState.SIGNUPS_OPEN, EventState.ROLL_CALL}),
    SignupCloseMode.END: frozenset(
        {EventState.SIGNUPS_OPEN, EventState.ROLL_CALL, EventState.IN_PROGRESS}
    ),
}

# States in which a self sign-up joins the waitlist instead of taking a seat.
LATE_STATES: frozenset[str] = frozenset({EventState.ROLL_CALL, EventState.IN_PROGRESS})


class WindowConfig(Protocol):
    staff_signup_lead_minutes: int | None
    contributor_signup_lead_minutes: int | None
    signup_close_mode: str
    signup_deadline_hours: int | None


class WindowEvent(WindowConfig, Protocol):
    state: str
    scheduled_at: datetime
    ends_at: datetime | None
    signups_open_at: datetime | None


def rank_lead_minutes(config: WindowConfig, rank: SignupRank) -> int:
    if rank == SignupRank.STAFF:
        return config.staff_signup_lead_minutes or 0
    if rank == SignupRank.CONTRIBUTOR:
        return config.contributor_signup_lead_minutes or 0
    return 0


def has_rank_windows(config: WindowConfig) -> bool:
    return bool(
        config.staff_signup_lead_minutes or config.contributor_signup_lead_minutes
    )


def opens_at(event: WindowEvent, ranks: Collection[SignupRank]) -> datetime | None:
    """When a member holding ``ranks`` may sign up; None when only the state opens."""
    if event.signups_open_at is None:
        return None
    lead = max((rank_lead_minutes(event, r) for r in ranks), default=0)
    return event.signups_open_at.astimezone(UTC) - timedelta(minutes=lead)


def rank_opens_at(event: WindowEvent) -> dict[SignupRank, datetime]:
    """Each rank's opening, staff first; empty without a normal opening time."""
    if event.signups_open_at is None:
        return {}
    found = {rank: opens_at(event, (rank,)) for rank in SignupRank}
    return {rank: at for rank, at in found.items() if at is not None}


def first_open_at(event: WindowEvent) -> datetime | None:
    return opens_at(event, tuple(SignupRank))


def accepting_states(config: WindowConfig) -> frozenset[str]:
    return _ACCEPTING_STATES.get(
        config.signup_close_mode, _ACCEPTING_STATES[SignupCloseMode.ROLL_CALL]
    )


def closes_at(event: WindowEvent) -> datetime | None:
    """The earliest timed close; None when only the state closes sign-ups."""
    # UTC first: aware arithmetic in a local zone is wall-clock across DST.
    start = event.scheduled_at.astimezone(UTC)
    candidates: list[datetime] = []
    if event.signup_close_mode == SignupCloseMode.START:
        candidates.append(start)
    elif event.signup_close_mode == SignupCloseMode.END and event.ends_at is not None:
        candidates.append(event.ends_at.astimezone(UTC))
    if event.signup_deadline_hours is not None:
        candidates.append(start - timedelta(hours=event.signup_deadline_hours))
    return min(candidates, default=None)


def is_late(event: WindowEvent, now: datetime) -> bool:
    """A sign-up now would join a running roll call or event.

    Under the default close (roll call) a sign-up past the start while signups
    are still open keeps today's seating, and so do system placements in a
    late state that does not take self sign-ups.
    """
    if event.state in LATE_STATES:
        return event.state in accepting_states(event)
    return (
        event.signup_close_mode != SignupCloseMode.ROLL_CALL
        and now >= event.scheduled_at
    )


def shows_window(config: WindowConfig) -> bool:
    """Whether sign-up posts list the windows; default settings show nothing new."""
    return (
        has_rank_windows(config)
        or config.signup_close_mode != SignupCloseMode.ROLL_CALL
        or config.signup_deadline_hours is not None
    )
