"""Series scheduling: generating occurrences, one-off events and the series config cascade."""

import calendar
import datetime
from collections.abc import Mapping
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.db import models, transaction
from django.utils import timezone

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from draft.services.configuration.registry import RegistrySubject, registry_for_subject
from draft.services.configuration.resolution import (
    owner_configuration_values,
    validate_owner_configuration,
)
from events.constants import EventState, RepeatFrequency, SignupOpenMode
from events.discord import notify_create_discord_event, notify_new_event
from events.discord.gates import repeater_generates
from events.event_lifecycle import (
    _has_signup_records,
    ensure_discord_event,
    teardown_event,
)
from events.lobby_password import log_lobby_password_changed, series_lobby_password
from events.models import (
    DiscordEventConfigMixin,
    DiscordTournamentConfigMixin,
    DotaLobbyConfigMixin,
    Event,
    EventConfigMixin,
    EventRepeater,
    TournamentTemplateMixin,
)
from events.rosters.materialize import materialize_rosters
from events.signup_schedule import SIGNUP_OPEN_POLICY_FIELDS, apply_signup_open_policy
from events.signups.capacity import lock_event
from events.tournament_sync import (
    changed_draft_option_fields,
    create_tournament_for_event,
    event_draft_option_values,
    same_selection,
    sync_tournament_from_event,
    validate_tournament_sync,
)
from lobby.passwords import PasswordMode
from org.models import OrgUser
from telemetry.logging import get_logger

logger = get_logger(__name__)


TOURNAMENT_TEMPLATE_FIELDS = [
    f.name for f in TournamentTemplateMixin._meta.get_fields() if hasattr(f, "column")
]

EVENT_CONFIG_FIELDS = [
    f.name for f in EventConfigMixin._meta.get_fields() if hasattr(f, "column")
]

DISCORD_CONFIG_FIELDS = [
    f.name for f in DiscordEventConfigMixin._meta.get_fields() if hasattr(f, "column")
]

DISCORD_TOURNAMENT_TEMPLATE_FIELDS = [
    f.name
    for f in DiscordTournamentConfigMixin._meta.get_fields()
    if hasattr(f, "column")
]

# Includes dota_lobby_password_mode but not the password itself, which
# series_lobby_password resolves.
DOTA_LOBBY_CONFIG_FIELDS = [
    f.name for f in DotaLobbyConfigMixin._meta.get_fields() if hasattr(f, "column")
]

REPEATER_CREATE_COPY_FIELDS = (
    TOURNAMENT_TEMPLATE_FIELDS
    + EVENT_CONFIG_FIELDS
    + DISCORD_CONFIG_FIELDS
    + DISCORD_TOURNAMENT_TEMPLATE_FIELDS
    + DOTA_LOBBY_CONFIG_FIELDS
)


def _python_weekday(sunday_zero_dow: int) -> int:
    """Convert Sunday=0 day-of-week to Python's datetime.weekday() (Monday=0).

    EventRepeater.day_of_week uses the JS/frontend convention (Sunday=0..Saturday=6)
    to match `DAY_LABELS` in frontend/app/components/events/schemas.ts. Python's
    `date.weekday()` returns Monday=0..Sunday=6, so we shift by one.
    """
    return (sunday_zero_dow - 1) % 7


def _get_next_occurrences(
    repeater: EventRepeater, from_date: datetime.date, to_date: datetime.date
) -> list[datetime.datetime]:
    """Calculate next occurrence datetimes for a repeater within a date range."""
    tz_info = ZoneInfo(repeater.timezone)
    occurrences = []
    end = to_date
    if repeater.ends_at:
        end = min(end, repeater.ends_at)

    if repeater.frequency == RepeatFrequency.DAILY:
        current = max(from_date, repeater.starts_at)
        while current <= end:
            dt = datetime.datetime.combine(
                current, repeater.time_of_day, tzinfo=tz_info
            )
            occurrences.append(dt)
            current += timedelta(days=1)

    elif repeater.frequency in (
        RepeatFrequency.WEEKLY,
        RepeatFrequency.EVERY_TWO_WEEKS,
    ):
        step = 7 if repeater.frequency == RepeatFrequency.WEEKLY else 14
        target_weekday = _python_weekday(repeater.day_of_week)
        current = max(from_date, repeater.starts_at)
        if repeater.frequency == RepeatFrequency.EVERY_TWO_WEEKS:
            current = repeater.starts_at
        while current.weekday() != target_weekday:
            current += timedelta(days=1)
        if current < from_date:
            missed_steps = ((from_date - current).days + step - 1) // step
            current += timedelta(days=missed_steps * step)
        while current <= end:
            dt = datetime.datetime.combine(
                current, repeater.time_of_day, tzinfo=tz_info
            )
            occurrences.append(dt)
            current += timedelta(days=step)

    elif repeater.frequency == RepeatFrequency.MONTHLY:
        target_day = repeater.starts_at.day
        current = max(from_date, repeater.starts_at)
        while current <= end:
            try:
                month_date = current.replace(day=target_day)
            except ValueError:
                last_day = calendar.monthrange(current.year, current.month)[1]
                month_date = current.replace(day=last_day)
            if from_date <= month_date <= end:
                dt = datetime.datetime.combine(
                    month_date, repeater.time_of_day, tzinfo=tz_info
                )
                occurrences.append(dt)
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1, day=1)
            else:
                current = current.replace(month=current.month + 1, day=1)

    return occurrences


def _copy_mixin_fields(
    source: models.Model, target: models.Model, field_names: list[str]
) -> None:
    """Copy mixin field values from source to target model instance."""
    for field_name in field_names:
        setattr(target, field_name, getattr(source, field_name))


def _today() -> datetime.date:
    """Return today's date. Extracted for testability."""
    return datetime.date.today()


@transaction.atomic
def _save_series_event(event: Event) -> None:
    """Snapshot staff once, in the same transaction as the new instance."""
    # A scheduler may hold an older repeater. Read both roles under the
    # same lock as the staff editor, before publishing any Discord tasks.
    series = (
        EventRepeater.objects.nocache()
        .select_for_update()
        .only("host_id")
        .get(pk=event.event_repeater_id, organization_id=event.organization_id)
    )
    staff_ids = set(series.helpers.nocache().values_list("pk", flat=True))
    if series.host_id is not None:
        staff_ids.add(series.host_id)
    active = set(
        OrgUser.objects.nocache()
        .active()
        .filter(
            organization_id=event.organization_id,
            user_id__in=staff_ids,
            user__is_active=True,
        )
        .values_list("user_id", flat=True)
    )
    event.host_id = series.host_id if series.host_id in active else None
    event.save()
    if active:
        event.helpers.add(*(active - {event.host_id}))
        event.series_admins.add(*active)


def generate_events_for_repeater(repeater: EventRepeater) -> list[Event]:
    """Generate upcoming events for a repeater. Returns list of created Events."""
    today = _today()
    if not repeater_generates(repeater, today).would_send:
        return []

    to_date = today + timedelta(days=repeater.generate_days_ahead)
    occurrences = _get_next_occurrences(repeater, today, to_date)

    created_events = []
    for dt in occurrences:
        if Event.objects.filter(event_repeater=repeater, scheduled_at=dt).exists():
            continue
        event = Event(
            organization=repeater.organization,
            event_repeater=repeater,
            name=repeater.name,
            description=repeater.description,
            scheduled_at=dt,
            state=EventState.UPCOMING,
            created_by=repeater.created_by,
        )
        _copy_mixin_fields(repeater, event, REPEATER_CREATE_COPY_FIELDS)
        # The series' fixed password, or a new random one.
        event.dota_lobby_password = series_lobby_password(repeater, "", "")
        event.tournament_date = dt
        apply_signup_open_policy(event, timezone.now())
        _save_series_event(event)
        create_tournament_for_event(event)
        materialize_rosters(event)
        ensure_discord_event(event)
        created_events.append(event)
        if repeater.discord_notify_new_events:
            notify_new_event(event)
        if event.discord_create_event:
            notify_create_discord_event(event)
    return created_events


class OccurrenceCollision(ValueError):
    """A requested one-off timestamp collides with an existing or generated occurrence."""


def off_schedule_collision(
    repeater: EventRepeater, scheduled_at: datetime.datetime
) -> str | None:
    """Why a one-off at `scheduled_at` would be rejected, or None when it is free."""
    if Event.objects.filter(
        event_repeater=repeater, scheduled_at=scheduled_at
    ).exists():
        return "An event in this series is already scheduled for that time."

    today = _today()
    horizon = max(
        scheduled_at.date(), today + timedelta(days=repeater.generate_days_ahead)
    )
    if scheduled_at in set(_get_next_occurrences(repeater, today, horizon)):
        return (
            "That time is a scheduled occurrence of this series. "
            "Pick a different time for a one-off event."
        )
    return None


def create_off_schedule_event(
    repeater: EventRepeater,
    *,
    scheduled_at: datetime.datetime,
    created_by: CustomUser | None,
    overrides: dict[str, Any] | None = None,
) -> Event:
    """Create a single event attached to `repeater` but outside its schedule.

    Mirrors generate_events_for_repeater for one caller-supplied instant. Not
    atomic, for the same reason: .delay() publishes to Redis immediately and the
    worker re-reads the row over the internal API, so an uncommitted event would
    be "not found". repeater.is_active is deliberately not checked — a paused
    series is a legitimate template.
    """
    collision = off_schedule_collision(repeater, scheduled_at)
    if collision is not None:
        raise OccurrenceCollision(collision)

    event = Event(
        organization=repeater.organization,
        event_repeater=repeater,
        name=repeater.name,
        description=repeater.description,
        scheduled_at=scheduled_at,
        state=EventState.UPCOMING,
        created_by=created_by,
        is_off_schedule=True,
    )
    _copy_mixin_fields(repeater, event, REPEATER_CREATE_COPY_FIELDS)
    event.dota_lobby_password = series_lobby_password(repeater, "", "")
    # Overrides win, the password included (OneOffEventCreateSerializer
    # validates it against the effective mode).
    for field_name, value in (overrides or {}).items():
        setattr(event, field_name, value)
    if event.dota_lobby_password_mode == PasswordMode.RANDOM and (
        "dota_lobby_password" not in (overrides or {})
    ):
        event.dota_lobby_password = ""  # generated by Event.save
    validate_owner_configuration(
        before=owner_configuration_values(repeater),
        effective=owner_configuration_values(event),
        registry=registry_for_subject(RegistrySubject(kind="repeater", pk=repeater.pk)),
    )
    event.tournament_date = scheduled_at
    apply_signup_open_policy(event, timezone.now())
    _save_series_event(event)

    create_tournament_for_event(event)
    materialize_rosters(event)
    ensure_discord_event(event)

    if repeater.discord_notify_new_events:
        notify_new_event(event)
    if event.discord_create_event:
        notify_create_discord_event(event)

    logger.info(
        "off_schedule_event_created",
        system="events",
        subsystem="services",
        repeater_id=repeater.pk,
        event_id=event.pk,
        scheduled_at=scheduled_at.isoformat(),
    )
    return event


SERIES_SHARED_FIELDS: tuple[str, ...] = ("name", "description")

REPEATER_SCHEDULE_FIELDS: tuple[str, ...] = (
    "day_of_week",
    "time_of_day",
    "timezone",
    "starts_at",
    "frequency",
    "is_active",
)

SERIES_CASCADE_CONFIG_FIELDS = [
    f for f in EVENT_CONFIG_FIELDS if f not in SIGNUP_OPEN_POLICY_FIELDS
]


def apply_repeater_config_to_event(repeater: EventRepeater, event: Event) -> None:
    """Copy the series config every cascade copies; the policy and password stay out."""
    for field_name in SERIES_SHARED_FIELDS:
        setattr(event, field_name, getattr(repeater, field_name))
    _copy_mixin_fields(repeater, event, TOURNAMENT_TEMPLATE_FIELDS)
    _copy_mixin_fields(repeater, event, SERIES_CASCADE_CONFIG_FIELDS)
    _copy_mixin_fields(repeater, event, DISCORD_CONFIG_FIELDS)
    _copy_mixin_fields(repeater, event, DOTA_LOBBY_CONFIG_FIELDS)


def validate_repeater_destinations(
    repeater: EventRepeater, values: Mapping[str, object] | None = None
) -> None:
    """Raise ConfigurationError before a cascade would misconfigure any upcoming event or tournament."""
    effective = dict(values or owner_configuration_values(repeater))
    for event in (
        Event.objects.nocache()
        .filter(
            event_repeater=repeater, state=EventState.UPCOMING, is_off_schedule=False
        )
        .select_related("tournament")
    ):
        before = owner_configuration_values(event)
        validate_owner_configuration(
            before=before,
            effective=effective,
            registry=registry_for_subject(RegistrySubject(kind="event", pk=event.pk)),
        )
        validate_tournament_sync(
            effective,
            event.tournament,
            config_changed=not same_selection(
                before["hero_draft_config"], effective["hero_draft_config"]
            ),
        )


@transaction.atomic
def sync_future_events(
    repeater: EventRepeater,
    *,
    realign_schedule: bool = False,
    policy_changed: bool = False,
) -> list[Event]:
    """Propagate repeater changes to all upcoming events in the series.

    Only updates events that haven't progressed past 'upcoming' state
    (i.e. signups haven't opened yet), so in-progress events are untouched.

    If realign_schedule=True (caller detected a day_of_week / time_of_day /
    timezone / starts_at / frequency / is_active change), UPCOMING rows whose
    scheduled_at is no longer in the repeater's new occurrence set are torn
    down via teardown_event (so they can't leave ghost Discord scheduled
    events behind), and any new occurrences not already present are INSERTED
    via generate_events_for_repeater. This eliminates the duplicate-occurrence
    problem where the next hourly generation produced new rows at the
    new schedule alongside the stale ones. Realign is skipped entirely for an
    inactive series — a paused series generates nothing, so realigning would
    only delete its remaining rows.

    Events with is_off_schedule=True are never realigned and never receive the
    config cascade: they are one-offs the series only hosts.

    Returns the list of touched Event instances so callers can chain a
    single invalidate_after_commit at the end of the request.

    The field cascade iterates DISCORD_CONFIG_FIELDS, which is auto-built
    from DiscordEventConfigMixin._meta.get_fields(), so every reminder
    field defined on the mixin is automatically copied. The CI guardrail
    RegistryMixinCoverageTest enforces that registry fields stay on the
    mixin.

    The signup open policy is copied only when the series policy changed
    (policy_changed), which also recomputes signups_open_at (None for manual).
    A schedule move recomputes it from each event's own policy, skipping
    manual events, so a per-event policy or hand-set time survives unrelated
    edits.
    """
    validate_repeater_destinations(repeater)
    if realign_schedule and repeater.is_active:
        # Compute the new occurrence set using the same helper that
        # generate_events_for_repeater uses — guarantees timestamp equality
        # between regenerated and pre-existing rows.
        today = _today()
        to_date = today + timedelta(days=repeater.generate_days_ahead)
        new_occurrences = set(_get_next_occurrences(repeater, today, to_date))

        # Ledger-bearing UPCOMING occurrences must survive realignment.
        doomed = (
            Event.objects.filter(
                event_repeater=repeater,
                state=EventState.UPCOMING,
            )
            .exclude(is_off_schedule=True)
            .exclude(scheduled_at__in=new_occurrences)
        )
        for event in list(doomed.order_by("pk")):
            with transaction.atomic():
                locked = lock_event(event)
                if (
                    locked.state != EventState.UPCOMING
                    or locked.is_off_schedule
                    or locked.event_repeater_id != repeater.pk
                    or locked.scheduled_at in new_occurrences
                ):
                    continue
                if _has_signup_records(locked.pk):
                    logger.info(
                        "realign_skipped_signup_records",
                        system="events",
                        subsystem="services",
                        event_id=locked.pk,
                        repeater_id=repeater.pk,
                    )
                    continue
                teardown_event(locked)

        # Generate any missing occurrences. The existing helper handles
        # the "row already exists" check via its pre-insert filter.
        generate_events_for_repeater(repeater)
    elif realign_schedule:
        logger.info(
            "realign_skipped_inactive_repeater",
            system="events",
            subsystem="services",
            repeater_id=repeater.pk,
        )

    future_events = list(
        Event.objects.filter(
            event_repeater=repeater,
            state=EventState.UPCOMING,
        )
        .exclude(is_off_schedule=True)
        .select_related("tournament")
    )
    update_fields = (
        list(SERIES_SHARED_FIELDS)
        + TOURNAMENT_TEMPLATE_FIELDS
        + SERIES_CASCADE_CONFIG_FIELDS
        + DISCORD_CONFIG_FIELDS
        + DOTA_LOBBY_CONFIG_FIELDS
        + ["dota_lobby_password"]
    )
    if policy_changed:
        update_fields += [*SIGNUP_OPEN_POLICY_FIELDS, "signups_open_at"]
    elif realign_schedule:
        update_fields.append("signups_open_at")
    now = timezone.now()
    for event in future_events:
        previous_password = event.dota_lobby_password
        previous_mode = event.dota_lobby_password_mode
        previous_draft_options = event_draft_option_values(event)
        apply_repeater_config_to_event(repeater, event)
        event.dota_lobby_password = series_lobby_password(
            repeater, previous_mode, previous_password
        )
        event.tournament_date = event.scheduled_at
        if policy_changed:
            _copy_mixin_fields(repeater, event, list(SIGNUP_OPEN_POLICY_FIELDS))
            apply_signup_open_policy(event, now)
        elif realign_schedule and event.signup_open_mode != SignupOpenMode.MANUAL:
            apply_signup_open_policy(event, now)
        event.save(update_fields=update_fields + ["tournament_date", "updated_at"])
        materialize_rosters(event)
        if event.dota_lobby_password != previous_password:
            log_lobby_password_changed(event, "series_cascade")
        sync_tournament_from_event(
            event, changed_draft_option_fields(previous_draft_options, event)
        )

    if future_events:
        invalidate_after_commit(*future_events)

    logger.info(
        "repeater_future_events_synced",
        system="events",
        subsystem="services",
        repeater_id=repeater.pk,
        count=len(future_events),
    )
    return future_events
