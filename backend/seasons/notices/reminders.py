"""Match reminders: one per lead time, and one late reminder when every lead is gone."""

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Literal

from seasons.models import Season, SeasonMatch, SeasonNotice
from seasons.models.choices import ChannelState, MatchStatus, NoticeStatus, TeamStatus
from seasons.notices.config import resolve_config
from seasons.notices.emit import NoticeItem, channel_state, notice_fields, stamp
from seasons.notices.schemas import MessageConfig, NoticeFacts, NotificationConfig
from seasons.services.guards import LIVE_SEASON_STATUSES

# Minutes before the second, third and fourth attempt.
REMINDER_RETRY = (1, 2, 4)
WINDOW_MAX = timedelta(minutes=60)
CATCH_UP_MIN = timedelta(minutes=30)


def send_window(lead: timedelta) -> timedelta:
    """How long after its due time a reminder is still worth sending."""
    return min(WINDOW_MAX, lead / 2)


def _message(config: NotificationConfig, key: str) -> MessageConfig | None:
    """The message's settings, or None when it is off."""
    if not config.enabled:
        return None
    return next((m for m in config.messages if m.key == key and m.enabled), None)


def _leads(reminder: MessageConfig) -> list[timedelta]:
    return [timedelta(minutes=minutes) for minutes in reminder.lead_minutes or ()]


def _item(
    match: SeasonMatch,
    scheduled_at: datetime,
    lead: int | Literal["late"],
    expires_at: datetime,
    *,
    channel_only: bool = False,
    changed_at: datetime | None = None,
) -> NoticeItem:
    teams = f"{match.team_a_id}-{match.team_b_id}"
    # A late reminder is about one change: going back to an earlier time is news.
    which = lead if changed_at is None else f"{lead}:{stamp(changed_at)}"
    return NoticeItem(
        key="season.match_reminder",
        unique=f"{match.pk}:{teams}:{stamp(scheduled_at)}:{which}",
        facts=NoticeFacts(
            match_id=match.pk,
            round=match.round,
            team_a_id=match.team_a_id,
            team_b_id=match.team_b_id,
            scheduled_at=scheduled_at,
            lead=lead,
            channel_only=channel_only or None,
        ),
        expires_at=expires_at,
    )


def _due_item(
    match: SeasonMatch, leads: Iterable[timedelta], now: datetime
) -> NoticeItem | None:
    """The reminder whose window is open; the shortest lead when windows overlap.

    The shortest lead's window also closes last, so a longer one never follows.
    """
    assert match.scheduled_at is not None
    left = match.scheduled_at - now
    due = [lead for lead in leads if lead - send_window(lead) < left <= lead]
    if not due:
        return None
    lead = min(due)
    return _item(
        match,
        match.scheduled_at,
        lead // timedelta(minutes=1),
        match.scheduled_at - lead + send_window(lead),
    )


def create_due_reminders(now: datetime) -> int:
    """Record the reminders whose send window is open; the sweep queues them."""
    seasons = Season.objects.filter(
        status__in=LIVE_SEASON_STATUSES, league__season_settings__enabled=True
    )
    leads: dict[int, list[timedelta]] = {}
    states: dict[int, ChannelState] = {}
    for season in seasons.only("pk", "notifications"):
        config = resolve_config(season.notifications)
        reminder = _message(config, "season.match_reminder")
        if reminder is None:
            continue
        state = channel_state(config, reminder, channel_only=False)
        if state is not None:
            leads[season.pk] = _leads(reminder)
            states[season.pk] = state
    if not leads:
        return 0
    matches = SeasonMatch.objects.filter(
        season_id__in=leads,
        status=MatchStatus.SCHEDULED,
        team_a__status=TeamStatus.APPROVED,
        team_b__status=TeamStatus.APPROVED,
        scheduled_at__gt=now,
        scheduled_at__lte=now + max(max(own) for own in leads.values()),
    ).order_by("scheduled_at", "pk")
    due = {
        item.notice_key: (match.season_id, item)
        for match in matches
        if (item := _due_item(match, leads[match.season_id], now)) is not None
    }
    if not due:
        return 0
    known = set(SeasonNotice.objects.filter(key__in=due).values_list("key", flat=True))
    new = [
        SeasonNotice(
            season_id=season_id,
            key=key,
            **notice_fields(item, states[season_id], now),
        )
        for key, (season_id, item) in due.items()
        if key not in known
    ]
    if new:
        SeasonNotice.objects.bulk_create(new, ignore_conflicts=True)
    return len(new)


def _move_reaches_everyone(config: NotificationConfig, reminder: MessageConfig) -> bool:
    moved = _message(config, "season.match_time_changed")
    return moved is not None and (
        moved.recipients == "roster" or reminder.recipients == "captains"
    )


def _already_reminded(
    match: SeasonMatch, leads: Iterable[timedelta], now: datetime
) -> bool:
    """Whether the sweep is done with the open window's reminder, sent or not."""
    due = _due_item(match, leads, now)
    return (
        due is not None
        and SeasonNotice.objects.filter(key=due.notice_key)
        .exclude(status=NoticeStatus.PENDING)
        .exists()
    )


def catch_up_items(
    season: Season,
    matches: Iterable[SeasonMatch],
    now: datetime,
    *,
    moved: bool = False,
) -> list[NoticeItem]:
    """Late reminders for matches set too close for any configured lead time, or moved
    back to a time whose reminder is already settled.

    ``moved`` leaves out the DMs when the message about the move already reaches
    everyone they would. The season's status is not checked: callers may
    not have saved it yet, and planning a notice checks it anyway.
    """
    config = resolve_config(season.notifications)
    reminder = _message(config, "season.match_reminder")
    if reminder is None:
        return []
    channel_only = moved and _move_reaches_everyone(config, reminder)
    leads = _leads(reminder)
    latest = min(lead - send_window(lead) for lead in leads)
    items: list[NoticeItem] = []
    for match in matches:
        if match.status != MatchStatus.SCHEDULED or match.scheduled_at is None:
            continue
        if match.team_a_id is None or match.team_b_id is None:
            continue
        left = match.scheduled_at - now
        if left < CATCH_UP_MIN:
            continue
        if left <= latest or (moved and _already_reminded(match, leads, now)):
            expires_at = now + min(WINDOW_MAX, left / 2)
            items.append(
                _item(
                    match,
                    match.scheduled_at,
                    "late",
                    expires_at,
                    channel_only=channel_only,
                    changed_at=now,
                )
            )
    return items
