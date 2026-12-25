"""Internal event, repeater and scheduled-event endpoints for Celery tasks and the Discord bot."""

from django.utils import timezone as tz
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.internal_api.auth import InternalServiceAuth, IsInternalService
from discordbot.models import ScheduledEvent
from events.completion import close_event
from events.constants import EventState
from events.models import Event, EventRepeater, RepeaterSubscription
from events.ready_check import READY_CHECK_HELD_MESSAGE, transition_with_ready_check
from events.repeater import generate_events_for_repeater
from events.rosters.read import rosters_prefetch
from events.serializers import EventSerializer
from events.signups.capacity import with_signup_counts
from events.signups.ledger import SignupActor
from org.models import OrgUser
from telemetry.logging import get_logger

log = get_logger(__name__)

_auth = [InternalServiceAuth]
_perm = [IsInternalService]


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def get_repeater_subscribers(request: Request, repeater_id: int) -> Response:
    """Get subscribers for a repeater with Discord IDs and org membership."""

    subs = RepeaterSubscription.objects.filter(
        event_repeater_id=repeater_id
    ).select_related("user")

    data = []
    for sub in subs:
        if not sub.user.discordId:
            continue
        org_user = OrgUser.objects.filter(
            user=sub.user,
            organization=sub.event_repeater.organization,
        ).first()
        data.append(
            {
                "user_pk": sub.user.pk,
                "discord_id": sub.user.discordId,
                "org_user_pk": org_user.pk if org_user else None,
            }
        )
    return Response(data)


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def get_due_scheduled_events(request: Request) -> Response:
    """Get ScheduledEvents that are due for posting."""

    now = tz.now()
    due = ScheduledEvent.objects.filter(
        is_active=True,
        next_post_at__lte=now,
        discord_message_id__isnull=True,
    ).select_related("template")

    data = [
        {
            "pk": se.pk,
            "is_recurring": se.is_recurring,
            "next_post_at": se.next_post_at.isoformat() if se.next_post_at else None,
            "template": {
                "name": se.template.name,
                "template_type": se.template.template_type,
                "title": se.template.title,
                "description": se.template.description,
                "color": se.template.color,
                "channel_id": se.template.channel_id,
                "include_rsvp": se.template.include_rsvp,
            },
        }
        for se in due
    ]
    return Response(data)


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def get_event_for_task(request: Request, event_id: int) -> Response:
    """Get full event data + org Discord config needed by celery tasks."""
    try:
        event = (
            with_signup_counts(
                Event.objects.select_related("organization", "event_repeater").filter(
                    pk=event_id
                )
            )
            .prefetch_related(rosters_prefetch())
            .get()
        )
    except Event.DoesNotExist:
        return Response({"error": "Event not found"}, status=status.HTTP_404_NOT_FOUND)

    data = EventSerializer(event).data
    data["organization_id"] = event.organization_id
    data["organization_discord_server_id"] = event.organization.discord_server_id or ""
    data["organization_logo"] = event.organization.logo or ""
    data["event_repeater_id"] = event.event_repeater_id
    return Response(data)


# ---------------------------------------------------------------------------
# ScheduledEvent (NOT cached — no invalidation needed)
# ---------------------------------------------------------------------------

SCHEDULED_EVENT_UPDATE_FIELDS = {"discord_message_id", "next_post_at"}


@api_view(["PATCH"])
@authentication_classes(_auth)
@permission_classes(_perm)
def update_scheduled_event(request: Request, pk: int) -> Response:
    """Update ScheduledEvent fields (whitelisted only)."""

    se = ScheduledEvent.objects.get(pk=pk)
    for field in SCHEDULED_EVENT_UPDATE_FIELDS:
        if field in request.data:
            setattr(se, field, request.data[field])
    se.save()
    return Response({"id": se.pk})


# ---------------------------------------------------------------------------
# Event state transition (CACHED — invalidate after writes)
# ---------------------------------------------------------------------------


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def transition_event_state(request: Request, pk: int) -> Response:
    """Transition event to a new state."""
    event = Event.objects.nocache().get(pk=pk)
    new_state = request.data.get("state")
    if not new_state:
        return Response({"error": "state required"}, status=status.HTTP_400_BAD_REQUEST)
    try:
        started = transition_with_ready_check(
            event, new_state, actor=SignupActor.system()
        )
    except ValueError as e:
        return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
    if not started:
        return Response(
            {"code": "ready_check_held", "error": READY_CHECK_HELD_MESSAGE},
            status=status.HTTP_409_CONFLICT,
        )
    return Response({"id": event.pk, "state": event.state})


_AUTO_CLOSE_TARGETS: dict[str, EventState] = {
    EventState.UPCOMING: EventState.CANCELLED,
    EventState.SIGNUPS_OPEN: EventState.CANCELLED,
    EventState.ROLL_CALL: EventState.COMPLETED,
    EventState.IN_PROGRESS: EventState.COMPLETED,
}
_AUTO_CLOSE_TERMINAL: frozenset[str] = frozenset(
    {EventState.COMPLETED, EventState.CANCELLED}
)


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def auto_close_event(request: Request, pk: int) -> Response:
    event = Event.objects.nocache().select_related("organization").filter(pk=pk).first()
    if event is None:
        return Response({"error": "Event not found"}, status=status.HTTP_404_NOT_FOUND)
    if event.state in _AUTO_CLOSE_TERMINAL:
        return Response({"closed": False, "state": event.state})
    target = _AUTO_CLOSE_TARGETS.get(event.state)
    if target is None:
        return Response(
            {"error": f"Cannot auto-close an event in state {event.state!r}"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    result = close_event(
        event,
        new_state=target,
        source="auto",
        expected_from=[s for s, t in _AUTO_CLOSE_TARGETS.items() if t == target],
    )
    return Response({"closed": result.closed, "state": result.state})


# ---------------------------------------------------------------------------
# EventRepeater (for generate_upcoming_events task)
# ---------------------------------------------------------------------------


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def get_active_repeaters(request: Request) -> Response:
    """List active repeaters for event generation task."""

    repeaters = EventRepeater.objects.filter(is_active=True).select_related(
        "organization", "tournament_league", "created_by"
    )
    data = []
    for r in repeaters:
        data.append(
            {
                "pk": r.pk,
                "name": r.name,
                "organization_id": r.organization_id,
            }
        )
    return Response(data)


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def generate_repeater_events(request: Request, repeater_id: int) -> Response:
    """Generate upcoming events for a specific repeater."""

    try:
        repeater = EventRepeater.objects.select_related(
            "organization", "tournament_league", "created_by"
        ).get(pk=repeater_id)
    except EventRepeater.DoesNotExist:
        return Response({"error": "Repeater not found"}, status=404)

    try:
        events = generate_events_for_repeater(repeater)
        return Response({"created_count": len(events)})
    except Exception as e:
        log.exception(
            "events_repeater_generate_failed",
            system="events",
            subsystem="scheduling",
            repeater_id=repeater_id,
            error=str(e),
        )
        return Response({"error": str(e)}, status=500)
