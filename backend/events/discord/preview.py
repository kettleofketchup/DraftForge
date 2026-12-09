"""Discord message previews built through the same builders and gates as the tasks.

Reads only: never sends, saves or calls the internal API. Every builder gets
its signups injected so none of them loops back.
"""

import copy
import datetime
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfoNotFoundError

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.utils import timezone

from app.models import CustomUser
from discordbot.payload_schema import DiscordMessage
from discordbot.payloads import (
    ChannelMessagePayload,
    build_channel_message_payload,
)
from discordbot.schemas import DiscordEventStateSchema
from events.constants import EventState, RepeatFrequency, SignupOpenMode
from events.discord.channels import (
    attendance_reminder_channel,
    new_event_channel,
    profile_reminder_channel,
)
from events.discord.embeds import (
    build_announcement_notice,
    build_announcement_v2,
    build_attendance_reminder_embed,
    build_new_event_embed,
    build_profile_reminder_embed,
    build_scheduled_event_payload,
    build_scheduled_event_sync_payload,
    build_subscriber_dm_v2,
)
from events.discord.gates import (
    Destination,
    GateResult,
    announcement_branch,
    announcement_notice_gate,
    announcement_send_state,
    attendance_reminder_gate,
    initial_state_for_new_event,
    new_event_post_gate,
    profile_reminder_gate,
    repeater_generates,
    scheduled_event_gate,
    scheduled_event_sync_gate,
    signup_post_channel,
    signup_post_destination,
    signup_post_gate,
    signup_reminder_gate,
    start_mention_gate,
)
from events.discord.preview_codes import GateCode, NoteCode
from events.discord.preview_schema import (
    DiscordPreviewResponse,
    EventContext,
    Gate,
    Mentions,
    NewEventContext,
    NewRepeaterContext,
    OrgDefaultsContext,
    PreviewContext,
    PreviewDestination,
    PreviewKind,
    PreviewStatus,
    RepeaterContext,
    ScheduledEventPreview,
    SeriesOneOffContext,
    Variant,
)
from events.discord.preview_values import (
    DiscordPreviewRepeaterValuesSerializer,
    DiscordPreviewValuesSerializer,
)
from events.discord.state import (
    latest_message_log_discord_id,
    latest_message_log_embed_data,
    load_discord_event_state,
    load_signups_for_embed,
    message_log_exists,
)
from events.models import (
    Event,
    EventRepeater,
    OrgEventDefaults,
    SignupLedgerEntry,
    normalize_event_fields,
)
from events.repeater import (
    REPEATER_CREATE_COPY_FIELDS,
    REPEATER_SCHEDULE_FIELDS,
    _copy_mixin_fields,
    _get_next_occurrences,
    _today,
    apply_repeater_config_to_event,
    off_schedule_collision,
)
from events.schemas import EventSignupSchema
from events.signup_schedule import (
    SIGNUP_OPEN_POLICY_FIELDS,
    apply_signup_open_policy,
    reapply_signup_open_policy_if_changed,
    signup_policy_snapshot,
)
from events.signups.capacity import with_signup_counts
from events.start_mention import build_start_mention_messages, start_mention_payload
from org.models import Organization
from org.permissions import has_org_staff_access
from telemetry.logging import get_logger

log = get_logger(__name__)

BUILDER_ERRORS: tuple[type[Exception], ...] = (
    ValueError,
    TypeError,
    OverflowError,
    ZoneInfoNotFoundError,
)


class PreviewInputError(Exception):
    """The form values cannot be turned into a message."""


PENDING_MESSAGE_ID = "0"
SCHEDULED_EVENT_KEPT_FIELDS: tuple[str, ...] = (
    "name",
    "scheduled_start_time",
    "scheduled_end_time",
    "entity_metadata",
)
SAMPLE_EVENT_NAME = "Example event"
SAMPLE_EVENT_LEAD = timedelta(days=7)
SAMPLE_CONFIG_REASONS: frozenset[GateCode] = frozenset(
    {"toggle_off", "no_channel", "no_signup_channel", "no_discord_server"}
)
OPEN_STATES: tuple[EventState, ...] = (EventState.SIGNUPS_OPEN, EventState.ROLL_CALL)
WEEKDAY_FREQUENCIES: tuple[str, ...] = (
    RepeatFrequency.WEEKLY,
    RepeatFrequency.EVERY_TWO_WEEKS,
)


@dataclass
class _Source:
    event: Event
    signups: Sequence[EventSignupSchema]
    discord_state: DiscordEventStateSchema
    saved: bool
    series_pending: bool = False
    sample: bool = False
    notes: list[NoteCode] = field(default_factory=list)
    note_args: dict[str, str] = field(default_factory=dict)


@dataclass
class _Early:
    status: PreviewStatus
    missing: list[str] = field(default_factory=list)
    gate: GateResult = field(default_factory=lambda: GateResult(False, []))


@dataclass
class _Built:
    gate: GateResult
    destination: Destination | None = None
    messages: list[DiscordMessage] = field(default_factory=list)
    variants: list[Variant] = field(default_factory=list)
    scheduled_event: ScheduledEventPreview | None = None
    notes: list[NoteCode] = field(default_factory=list)
    note_args: dict[str, str] = field(default_factory=dict)
    mentions: dict[str, str] = field(default_factory=dict)


def _message(wire: ChannelMessagePayload) -> tuple[DiscordMessage, str | None]:
    body = wire["body"]
    if wire["path_kind"] == "threads":
        return DiscordMessage.model_validate(body["message"]), body["name"]
    return DiscordMessage.model_validate(body), None


def _in_send_state(event: Event) -> Event:
    send_event = copy.copy(event)
    send_event.state = announcement_send_state()
    return send_event


def _fired(source: str, event: Event) -> bool:
    return event.pk is not None and message_log_exists(source, event.pk)


def _announcement_channel(event: Event) -> Destination:
    return Destination(
        type="channel", channel_id=event.discord_announcement_channel_id or None
    )


def _signup_wire(event: Event, result: dict[str, Any]) -> ChannelMessagePayload:
    return build_channel_message_payload(
        result["embeds"],
        components=result["components"],
        content=result.get("content"),
        allowed_mentions=result.get("allowed_mentions"),
        forum_thread_name=event.discord_event_title or event.name,
    )


def _fallback_wire(result: dict[str, Any]) -> ChannelMessagePayload:
    return build_channel_message_payload(
        result["embeds"], components=result["components"]
    )


def _signup_permalink(event: Event, state: DiscordEventStateSchema) -> str | None:
    guild_id = event.organization.discord_server_id
    if not (guild_id and state.signup_posted and state.signup_message_id):
        return None
    channel_id = signup_post_channel(state)
    return f"https://discord.com/channels/{guild_id}/{channel_id}/{state.signup_message_id}"


def _pending_signup_permalink(event: Event) -> str | None:
    guild_id = event.organization.discord_server_id
    if not guild_id:
        return None
    channel_id = event.discord_post_signups_channel_id
    return f"https://discord.com/channels/{guild_id}/{channel_id}/{PENDING_MESSAGE_ID}"


def _signup_post(src: _Source) -> _Built:
    event = src.event
    result = build_announcement_v2(_in_send_state(event), signups=src.signups)
    notes: list[NoteCode] = []
    if announcement_branch(event) == "fallback_signup_post":
        message, thread_name = _message(_fallback_wire(result))
        if result.get("content"):
            notes.append("fallback_drops_role_mentions")
    else:
        message, thread_name = _message(_signup_wire(event, result))
    destination = signup_post_destination(event)
    if destination is not None and thread_name is not None:
        destination = Destination(**{**asdict(destination), "thread_name": thread_name})

    variants: list[Variant] = []
    if event.state != announcement_send_state():
        notes.append("shown_as_posted_when_signups_open")
        if src.discord_state.signup_posted:
            current = build_announcement_v2(event, signups=src.signups)
            edit, _ = _message(_fallback_wire(current))
            variants.append(Variant(code="current_post", messages=[edit]))
            notes.append("edits_refresh_embed_only")

    gate = signup_post_gate(
        event,
        discord_state=src.discord_state,
        already_fired=_fired("event_announcement", event),
    )
    return _Built(
        gate=gate,
        destination=destination,
        messages=[message],
        variants=variants,
        notes=notes,
    )


def _announcement_notice(src: _Source) -> _Built:
    event = src.event
    send_event = _in_send_state(event)
    branch = announcement_branch(event)
    notes: list[NoteCode] = []
    if branch == "fallback_signup_post":
        result = build_announcement_v2(send_event, signups=src.signups)
        message, _ = _message(_fallback_wire(result))
        notes.append("fallback_replaces_notice")
        if result.get("content"):
            notes.append("fallback_drops_role_mentions")
        fired = _fired("event_announcement", event)
    else:
        link = _signup_permalink(event, src.discord_state)
        pending = link is None and branch == "signup_post_and_notice"
        if pending:
            link = _pending_signup_permalink(event)
        notice = build_announcement_notice(send_event, link)
        message, _ = _message(
            build_channel_message_payload(
                notice["embed"],
                content=notice.get("content"),
                allowed_mentions=notice.get("allowed_mentions"),
            )
        )
        if branch == "signup_post_and_notice":
            notes += [
                "signup_post_in_signup_channel",
                "notice_falls_back_if_signup_post_fails",
            ]
        if pending and link is not None:
            notes.append("signup_link_points_to_post")
        fired = _fired("event_notice", event)
    gate = announcement_notice_gate(
        event, discord_state=src.discord_state, already_fired=fired
    )
    return _Built(
        gate=gate,
        destination=_announcement_channel(event),
        messages=[message],
        notes=notes,
    )


def _channel_reminder(
    builder: Callable[..., dict[str, Any]],
    gate_fn: Callable[..., GateResult],
    source: str,
    channel_fn: Callable[[Event], str],
    notes: list[NoteCode] | None = None,
) -> Callable[[_Source], _Built]:
    def build(src: _Source) -> _Built:
        result = builder(src.event, signups=src.signups)
        message, _ = _message(
            build_channel_message_payload(
                result["embed"], components=result.get("components")
            )
        )
        gate = gate_fn(
            src.event,
            discord_state=src.discord_state,
            already_fired=_fired(source, src.event),
        )
        return _Built(
            gate=gate,
            destination=Destination(
                type="channel", channel_id=channel_fn(src.event) or None
            ),
            messages=[message],
            notes=list(notes or []),
        )

    return build


def _start_mention(src: _Source) -> _Built:
    event = src.event
    state = src.discord_state
    reply_to = state.signup_message_id if state.signup_posted else None
    built = build_start_mention_messages(event, src.signups)
    messages: list[DiscordMessage] = []
    for chunk in built.chunks:
        payload = start_mention_payload(chunk, reply_to)
        message, _ = _message(
            build_channel_message_payload(
                payload["embeds"],
                content=payload["content"],
                allowed_mentions=payload["allowed_mentions"],
                message_reference=payload["message_reference"],
            )
        )
        messages.append(message)
    mentioned = {i for chunk in built.chunks for i in chunk.user_ids}
    users = {
        s.user_data.discordId: s.display_name
        for s in src.signups
        if s.user_data and s.user_data.discordId in mentioned
    }
    reasons: list[GateCode] = list(
        start_mention_gate(
            event,
            discord_state=state,
            already_fired=_fired("start_mention", event),
        ).reasons
    )
    note_args: dict[str, str] = {}
    if not built.chunks:
        reasons.append("no_recipients")
        note_args["header"] = built.header
    return _Built(
        gate=GateResult(would_send=not reasons, reasons=reasons),
        destination=Destination(
            type="reply",
            channel_id=signup_post_channel(state) if reply_to else None,
            reply_to_message_id=reply_to,
        ),
        messages=messages,
        note_args=note_args,
        mentions=users,
    )


def _new_event_post(src: _Source) -> _Built:
    event = src.event
    message, _ = _message(build_channel_message_payload(build_new_event_embed(event)))
    reasons: list[GateCode] = []
    repeater = event.event_repeater
    if repeater is None:
        reasons.append("not_a_series")
    elif not repeater.discord_notify_new_events:
        reasons.append("toggle_off")
    reasons += new_event_post_gate(
        event,
        discord_state=src.discord_state,
        already_fired=_fired("new_event", event),
    ).reasons
    return _Built(
        gate=GateResult(would_send=not reasons, reasons=reasons),
        destination=Destination(
            type="channel", channel_id=new_event_channel(event) or None
        ),
        messages=[message],
    )


def _signup_reminder(src: _Source) -> _Built:
    message = DiscordMessage.model_validate(
        build_subscriber_dm_v2(src.event, signup_count=src.event.signup_count)
    )
    gate = signup_reminder_gate(
        src.event,
        discord_state=src.discord_state,
        already_fired=_fired("signup_reminder", src.event),
    )
    return _Built(
        gate=gate,
        destination=Destination(type="dm", channel_id=None),
        messages=[message],
        notes=["dm_per_subscriber"],
    )


def _scheduled_event(src: _Source) -> _Built:
    event = src.event
    payload = build_scheduled_event_payload(event)
    fired = bool(src.discord_state.scheduled_event_id) or _fired(
        "create_discord_event", event
    )
    return _Built(
        gate=scheduled_event_gate(
            event, discord_state=src.discord_state, already_fired=fired
        ),
        destination=Destination(type="scheduled_event", channel_id=None),
        scheduled_event=ScheduledEventPreview.model_validate(payload),
    )


def _scheduled_event_sync(src: _Source) -> _Built:
    event = src.event
    sync = build_scheduled_event_sync_payload(
        event,
        event.signup_count,
        event.confirmed_count,
    )
    created_id = (
        latest_message_log_discord_id("create_discord_event", event.pk)
        if event.pk is not None
        else None
    )
    current = build_scheduled_event_payload(event)
    created = (
        latest_message_log_embed_data("create_discord_event", event.pk)
        if created_id
        else None
    )
    notes: list[NoteCode] = ["sync_overwrites_description"]
    base = current
    if created and all(key in created for key in SCHEDULED_EVENT_KEPT_FIELDS):
        base = created
        if any(
            created.get(key) != current.get(key) for key in SCHEDULED_EVENT_KEPT_FIELDS
        ):
            notes.append("sync_keeps_created_name_and_time")
    return _Built(
        gate=scheduled_event_sync_gate(
            event,
            scheduled_event_message_id=created_id,
            discord_state=src.discord_state,
        ),
        destination=Destination(type="scheduled_event", channel_id=None),
        scheduled_event=ScheduledEventPreview.model_validate({**base, **sync}),
        notes=notes,
    )


KIND_BUILDERS: dict[PreviewKind, Callable[[_Source], _Built]] = {
    "scheduled_event": _scheduled_event,
    "scheduled_event_sync": _scheduled_event_sync,
    "signup_reminder": _signup_reminder,
    "profile_reminder": _channel_reminder(
        build_profile_reminder_embed,
        profile_reminder_gate,
        "profile_reminder",
        profile_reminder_channel,
        notes=["dm_per_incomplete_signup"],
    ),
    "attendance_reminder": _channel_reminder(
        build_attendance_reminder_embed,
        attendance_reminder_gate,
        "attendance_reminder",
        attendance_reminder_channel,
    ),
    "start_mention": _start_mention,
    "signup_post": _signup_post,
    "announcement_notice": _announcement_notice,
    "new_event_post": _new_event_post,
}


def _authorize(user: CustomUser, organization: Organization) -> None:
    if not has_org_staff_access(user, organization):
        raise PermissionDenied("Only organization staff can preview Discord posts.")


def _load_event(event_id: int) -> Event:
    event = with_signup_counts(
        Event.objects.nocache()
        .select_related("organization", "event_repeater")
        .filter(pk=event_id)
    ).first()
    if event is None:
        raise Http404("Event not found.")
    return event


def _validated_values(values: dict[str, Any]) -> dict[str, Any]:
    serializer = DiscordPreviewValuesSerializer(data=values, partial=True)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _validated_repeater_values(values: dict[str, Any]) -> dict[str, Any]:
    serializer = DiscordPreviewRepeaterValuesSerializer(data=values, partial=True)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def apply_event_overrides(event: Event, validated: dict[str, Any]) -> None:
    before = signup_policy_snapshot(event)
    upcoming = event.state == EventState.UPCOMING
    for attr, value in validated.items():
        setattr(event, attr, value)
    if upcoming:
        reapply_signup_open_policy_if_changed(event, before, timezone.now())
    normalize_event_fields(event)


def _load_organization(organization_id: int) -> Organization:
    organization = Organization.objects.filter(pk=organization_id).first()
    if organization is None:
        raise Http404("Organization not found.")
    return organization


def _load_repeater(repeater_id: int) -> EventRepeater:
    repeater = (
        EventRepeater.objects.nocache()
        .select_related("organization")
        .filter(pk=repeater_id)
        .first()
    )
    if repeater is None:
        raise Http404("Series not found.")
    return repeater


def _unsaved_source(event: Event, **extra: Any) -> _Source:
    event.signup_count = 0
    event.confirmed_count = 0
    normalize_event_fields(event)
    return _Source(
        event=event,
        signups=[],
        discord_state=DiscordEventStateSchema(
            has_discord_event=bool(event.organization.discord_server_id)
        ),
        saved=False,
        notes=["unsaved_links"],
        **extra,
    )


def _saved_source(event: Event, **extra: Any) -> _Source:
    return _Source(
        event=event,
        signups=load_signups_for_embed(event.pk),
        discord_state=load_discord_event_state(event.pk),
        saved=True,
        **extra,
    )


def _missing_event_inputs(event: Event) -> list[str]:
    missing: list[str] = []
    if not (event.name or "").strip():
        missing.append("name")
    if event.scheduled_at is None:
        missing.append("scheduled_at")
    return missing


def _org_policy_defaults(organization: Organization, event: Event) -> None:
    defaults = OrgEventDefaults.objects.filter(organization=organization).first()
    if defaults is None:
        return
    for name in SIGNUP_OPEN_POLICY_FIELDS:
        setattr(event, name, getattr(defaults, name))


def _new_event_source(
    context: NewEventContext,
    values: dict[str, Any],
    user: CustomUser,
    open_signups: bool,
) -> _Source | _Early:
    organization = _load_organization(context.organization_id)
    _authorize(user, organization)
    validated = _validated_values(values)
    event = Event(organization=organization, created_by=user)
    _org_policy_defaults(organization, event)
    for attr, value in validated.items():
        setattr(event, attr, value)
    missing = _missing_event_inputs(event)
    if missing:
        return _Early(status="needs_input", missing=missing)
    apply_signup_open_policy(event, timezone.now())
    event.state = initial_state_for_new_event(open_signups)
    return _unsaved_source(event)


def _series_one_off_source(
    context: SeriesOneOffContext,
    values: dict[str, Any],
    user: CustomUser,
    open_signups: bool,
) -> _Source | _Early:
    repeater = _load_repeater(context.repeater_id)
    _authorize(user, repeater.organization)
    validated = _validated_values(values)
    event = Event(
        organization=repeater.organization,
        event_repeater=repeater,
        name=repeater.name,
        description=repeater.description,
        state=EventState.UPCOMING,
        created_by=user,
        is_off_schedule=True,
    )
    _copy_mixin_fields(repeater, event, REPEATER_CREATE_COPY_FIELDS)
    for attr, value in validated.items():
        setattr(event, attr, value)
    missing = _missing_event_inputs(event)
    if missing:
        return _Early(status="needs_input", missing=missing)
    if off_schedule_collision(repeater, event.scheduled_at) is not None:
        return _Early(status="ok", gate=GateResult(False, ["occurrence_collision"]))
    event.tournament_date = event.scheduled_at
    apply_signup_open_policy(event, timezone.now())
    event.state = initial_state_for_new_event(open_signups)
    return _unsaved_source(event)


def _org_defaults_source(
    context: OrgDefaultsContext, values: dict[str, Any], user: CustomUser
) -> _Source:
    organization = _load_organization(context.organization_id)
    _authorize(user, organization)
    validated = _validated_values(values)
    validated.pop("scheduled_at", None)
    validated.pop("ends_at", None)
    event = Event(organization=organization, created_by=user)
    for attr, value in validated.items():
        setattr(event, attr, value)
    if not (event.name or "").strip():
        event.name = SAMPLE_EVENT_NAME
    start = timezone.now() + SAMPLE_EVENT_LEAD
    event.scheduled_at = start.replace(minute=0, second=0, microsecond=0)
    event.tournament_date = event.scheduled_at
    apply_signup_open_policy(event, timezone.now())
    event.state = initial_state_for_new_event(False)
    source = _unsaved_source(event, sample=True)
    source.notes = ["sample_event"]
    return source


def _schedule_complete(repeater: EventRepeater) -> bool:
    if not (repeater.frequency and repeater.time_of_day and repeater.starts_at):
        return False
    if repeater.frequency in WEEKDAY_FREQUENCIES and repeater.day_of_week is None:
        return False
    return bool(repeater.timezone)


def _occurrence_window(
    repeater: EventRepeater, today: datetime.date
) -> list[datetime.datetime]:
    to_date = today + timedelta(days=repeater.generate_days_ahead)
    return _get_next_occurrences(repeater, today, to_date)


def _first_new_occurrence(
    repeater: EventRepeater, today: datetime.date
) -> datetime.datetime | None:
    taken: set[datetime.datetime] = set()
    if repeater.pk is not None:
        taken = set(
            Event.objects.nocache()
            .filter(event_repeater_id=repeater.pk)
            .values_list("scheduled_at", flat=True)
        )
    for occurrence in _occurrence_window(repeater, today):
        if occurrence not in taken:
            return occurrence
    return None


def _taken_occurrences(
    repeater: EventRepeater, kept: set[datetime.datetime] | None
) -> tuple[set[datetime.datetime], dict[datetime.datetime, int]]:
    taken: set[datetime.datetime] = set()
    survivors: dict[datetime.datetime, int] = {}
    if repeater.pk is None:
        return taken, survivors
    rows = Event.objects.nocache().filter(event_repeater_id=repeater.pk)
    if kept is None:
        return set(rows.values_list("scheduled_at", flat=True)), survivors
    rows = rows.annotate(
        has_ledger=Exists(SignupLedgerEntry.objects.filter(event_id=OuterRef("pk")))
    )
    for pk, scheduled_at, state, off_schedule, has_ledger in rows.values_list(
        "pk", "scheduled_at", "state", "is_off_schedule", "has_ledger"
    ):
        doomed = (
            state == EventState.UPCOMING
            and not off_schedule
            and scheduled_at not in kept
        )
        if not doomed:
            taken.add(scheduled_at)
        elif has_ledger:
            survivors[scheduled_at] = pk
    return taken, survivors


SERIES_LOOKAHEAD_DAYS: int = 400


@dataclass
class _Ahead:
    occurrence: datetime.datetime
    generates_on: datetime.date
    survivor_pk: int | None = None


def _next_occurrence_past_horizon(
    repeater: EventRepeater,
    today: datetime.date,
    kept: set[datetime.datetime] | None,
) -> _Ahead | Literal["ended"] | None:
    taken, survivors = _taken_occurrences(repeater, kept)
    ahead = timedelta(days=repeater.generate_days_ahead)
    last_day = max(today + ahead, repeater.starts_at) + timedelta(
        days=SERIES_LOOKAHEAD_DAYS
    )
    day = max(today + timedelta(days=1), repeater.starts_at - ahead)
    while day <= last_day:
        if repeater.ends_at and day > repeater.ends_at:
            return "ended"
        for occurrence in _get_next_occurrences(repeater, day, day + ahead):
            if occurrence in survivors:
                return _Ahead(occurrence, day, survivors[occurrence])
            if occurrence not in taken:
                return _Ahead(occurrence, day)
        day += timedelta(days=1)
    if repeater.ends_at and repeater.ends_at <= last_day:
        return "ended"
    return None


def _synthesized_event(
    repeater: EventRepeater, scheduled_at: datetime.datetime
) -> Event:
    event = Event(
        organization=repeater.organization,
        event_repeater=repeater,
        name=repeater.name,
        description=repeater.description,
        scheduled_at=scheduled_at,
        state=EventState.UPCOMING,
        created_by=repeater.created_by,
    )
    _copy_mixin_fields(repeater, event, REPEATER_CREATE_COPY_FIELDS)
    event.tournament_date = scheduled_at
    apply_signup_open_policy(event, timezone.now())
    return event


def _earlier_open_event(
    repeater: EventRepeater, before: datetime.datetime
) -> Event | None:
    if repeater.pk is None:
        return None
    return (
        Event.objects.nocache()
        .filter(
            event_repeater_id=repeater.pk,
            state__in=OPEN_STATES,
            scheduled_at__lt=before,
        )
        .exclude(is_off_schedule=True)
        .order_by("scheduled_at")
        .first()
    )


def _first_upcoming_event(
    repeater: EventRepeater, kept: set[datetime.datetime] | None
) -> Event | None:
    if repeater.pk is None:
        return None
    events = (
        Event.objects.nocache()
        .select_related("organization")
        .filter(event_repeater_id=repeater.pk, state=EventState.UPCOMING)
        .exclude(is_off_schedule=True)
    )
    if kept is not None:
        events = events.alias(
            has_ledger=Exists(SignupLedgerEntry.objects.filter(event_id=OuterRef("pk")))
        ).filter(Q(scheduled_at__in=kept) | Q(has_ledger=True))
    return with_signup_counts(events.order_by("scheduled_at")).first()


def _existing_series_source(
    repeater: EventRepeater, event: Event, policy_changed: bool, realign: bool
) -> _Source:
    event.event_repeater = repeater
    apply_repeater_config_to_event(repeater, event)
    event.tournament_date = event.scheduled_at
    if policy_changed:
        _copy_mixin_fields(repeater, event, list(SIGNUP_OPEN_POLICY_FIELDS))
        apply_signup_open_policy(event, timezone.now())
    elif realign and event.signup_open_mode != SignupOpenMode.MANUAL:
        apply_signup_open_policy(event, timezone.now())
    normalize_event_fields(event)
    return _saved_source(event)


def _series_source(
    repeater: EventRepeater, policy_changed: bool, schedule_changed: bool
) -> _Source | _Early:
    today = _today()
    generates = repeater_generates(repeater, today)
    realign = schedule_changed and repeater.is_active
    if realign and not _schedule_complete(repeater):
        return _Early(status="needs_input", missing=["schedule"])
    kept = set(_occurrence_window(repeater, today)) if realign else None
    existing = _first_upcoming_event(repeater, kept)
    occurrence = None
    if generates.would_send and (existing is None or realign):
        if not _schedule_complete(repeater):
            return _Early(status="needs_input", missing=["schedule"])
        occurrence = _first_new_occurrence(repeater, today)
    if existing is not None and (
        occurrence is None or existing.scheduled_at < occurrence
    ):
        source = _existing_series_source(repeater, existing, policy_changed, realign)
    elif occurrence is not None:
        source = _unsaved_source(
            _synthesized_event(repeater, occurrence),
            series_pending=repeater.pk is None,
        )
    elif not generates.would_send:
        return _Early(status="ok", gate=generates)
    else:
        ahead = _next_occurrence_past_horizon(repeater, today, kept)
        if not isinstance(ahead, _Ahead):
            if ahead is None:
                log.warning(
                    "discord_preview_no_free_occurrence",
                    system="events",
                    subsystem="discord_preview",
                    repeater_id=repeater.pk,
                )
            return _Early(status="ok", gate=GateResult(False, ["series_ended"]))
        survivor = (
            with_signup_counts(
                Event.objects.nocache()
                .select_related("organization")
                .filter(pk=ahead.survivor_pk)
            ).first()
            if ahead.survivor_pk is not None
            else None
        )
        if survivor is not None:
            source = _existing_series_source(
                repeater, survivor, policy_changed, realign
            )
        else:
            source = _unsaved_source(
                _synthesized_event(repeater, ahead.occurrence),
                series_pending=repeater.pk is None,
            )
            source.notes = ["next_event_not_generated_yet"]
            source.note_args.update(
                next_occurrence_at=ahead.occurrence.isoformat(),
                generates_on=ahead.generates_on.isoformat(),
                generate_days_ahead=str(repeater.generate_days_ahead),
            )
    if not generates.would_send:
        source.notes.append("existing_event_still_posts")
        source.note_args["series_gate"] = generates.reasons[0]
    earlier = _earlier_open_event(repeater, source.event.scheduled_at)
    if earlier is not None:
        source.notes.append("next_event_already_open_not_updated")
        source.note_args["scheduled_at"] = earlier.scheduled_at.isoformat()
    return source


def _apply_repeater_values(
    repeater: EventRepeater, validated: dict[str, Any]
) -> tuple[bool, bool]:
    watched = (*SIGNUP_OPEN_POLICY_FIELDS, *REPEATER_SCHEDULE_FIELDS)
    before = {name: getattr(repeater, name) for name in watched}
    for attr, value in validated.items():
        setattr(repeater, attr, value)
    normalize_event_fields(repeater)
    policy_changed = any(
        before[name] != getattr(repeater, name) for name in SIGNUP_OPEN_POLICY_FIELDS
    )
    schedule_changed = any(
        before[name] != getattr(repeater, name) for name in REPEATER_SCHEDULE_FIELDS
    )
    return policy_changed, schedule_changed


def _repeater_source(
    context: RepeaterContext, values: dict[str, Any], user: CustomUser
) -> _Source | _Early:
    repeater = _load_repeater(context.repeater_id)
    _authorize(user, repeater.organization)
    policy_changed, schedule_changed = _apply_repeater_values(
        repeater, _validated_repeater_values(values)
    )
    return _series_source(repeater, policy_changed, schedule_changed)


def _new_repeater_source(
    context: NewRepeaterContext, values: dict[str, Any], user: CustomUser
) -> _Source | _Early:
    organization = _load_organization(context.organization_id)
    _authorize(user, organization)
    repeater = EventRepeater(organization=organization, created_by=user)
    _apply_repeater_values(repeater, _validated_repeater_values(values))
    if not (repeater.name or "").strip():
        return _Early(status="needs_input", missing=["name"])
    return _series_source(repeater, policy_changed=False, schedule_changed=False)


def _event_source(
    context: EventContext, values: dict[str, Any], user: CustomUser
) -> _Source:
    event = _load_event(context.event_id)
    _authorize(user, event.organization)
    apply_event_overrides(event, _validated_values(values))
    return _saved_source(event)


def _resolve(
    context: PreviewContext,
    values: dict[str, Any],
    user: CustomUser,
    open_signups: bool,
) -> _Source | _Early:
    if isinstance(context, EventContext):
        return _event_source(context, values, user)
    if isinstance(context, NewEventContext):
        return _new_event_source(context, values, user, open_signups)
    if isinstance(context, SeriesOneOffContext):
        return _series_one_off_source(context, values, user, open_signups)
    if isinstance(context, RepeaterContext):
        return _repeater_source(context, values, user)
    if isinstance(context, NewRepeaterContext):
        return _new_repeater_source(context, values, user)
    return _org_defaults_source(context, values, user)


def _source_gate(gate: GateResult, source: _Source) -> GateResult:
    if source.sample:
        reasons = [r for r in gate.reasons if r in SAMPLE_CONFIG_REASONS]
    elif source.series_pending:
        reasons = [r for r in gate.reasons if r != "not_a_series"]
    else:
        return gate
    return GateResult(would_send=not reasons, reasons=reasons)


def _response(
    kind: PreviewKind, built: _Built, source: _Source
) -> DiscordPreviewResponse:
    destination = (
        PreviewDestination(**asdict(built.destination)) if built.destination else None
    )
    gate = _source_gate(built.gate, source)
    return DiscordPreviewResponse(
        kind=kind,
        status="ok",
        saved=source.saved,
        gate=Gate(would_send=gate.would_send, reasons=gate.reasons),
        destination=destination,
        messages=built.messages,
        variants=built.variants,
        scheduled_event=built.scheduled_event,
        notes=[*source.notes, *built.notes],
        note_args={**source.note_args, **built.note_args},
        mentions=Mentions(users=built.mentions),
    )


def _early_response(kind: PreviewKind, early: _Early) -> DiscordPreviewResponse:
    return DiscordPreviewResponse(
        kind=kind,
        status=early.status,
        missing=early.missing,
        saved=False,
        gate=Gate(would_send=early.gate.would_send, reasons=early.gate.reasons),
    )


def _context_ids(context: PreviewContext) -> dict[str, int]:
    return {
        name: value
        for name, value in context.model_dump().items()
        if name.endswith("_id")
    }


def build_discord_preview(
    kind: PreviewKind,
    context: PreviewContext,
    values: dict[str, Any],
    user: CustomUser,
    *,
    open_signups: bool = False,
) -> DiscordPreviewResponse:
    honour_open = isinstance(context, (NewEventContext, SeriesOneOffContext))
    ids = _context_ids(context)
    try:
        resolved = _resolve(context, values, user, open_signups and honour_open)
        if isinstance(resolved, _Early):
            response = _early_response(kind, resolved)
        else:
            if resolved.event.pk is not None:
                ids["event_id"] = resolved.event.pk
            response = _response(kind, KIND_BUILDERS[kind](resolved), resolved)
    except BUILDER_ERRORS as exc:
        log.warning(
            "discord_preview_input_error",
            system="events",
            subsystem="discord_preview",
            kind=kind,
            context_type=context.type,
            error_type=type(exc).__name__,
            **ids,
        )
        raise PreviewInputError("These values cannot be previewed.") from exc
    log.info(
        "discord_preview_built",
        system="events",
        subsystem="discord_preview",
        kind=kind,
        context_type=context.type,
        status=response.status,
        **ids,
    )
    return response
