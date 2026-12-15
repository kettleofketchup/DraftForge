"""Which tournaments currently accept user signups through their source event."""

from datetime import datetime

from django.utils import timezone

from events.models import Event
from events.signup_windows import closes_at, has_rank_windows
from events.signups.admission import self_serve_open_q


def user_signups_open_tournament_ids(now: datetime | None = None) -> set[int]:
    """Tournament ids whose source event admits self-serve signups now.

    User-agnostic: the normal window and the timed close apply.
    """
    now = now or timezone.now()
    return {
        event.tournament_id
        for event in Event.objects.filter(self_serve_open_q(), tournament__isnull=False)
        .nocache()
        .only(
            "tournament_id",
            "state",
            "scheduled_at",
            "ends_at",
            "signups_open_at",
            "signup_close_mode",
            "signup_deadline_hours",
            "staff_signup_lead_minutes",
            "contributor_signup_lead_minutes",
        )
        if event.tournament_id is not None and _normal_window_open(event, now)
    }


def _normal_window_open(event: Event, now: datetime) -> bool:
    if (
        has_rank_windows(event)
        and event.signups_open_at is not None
        and now < event.signups_open_at
    ):
        return False
    closed = closes_at(event)
    return closed is None or now < closed
