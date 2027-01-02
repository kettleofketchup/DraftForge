"""Cancelling and tearing down events and series, and the DiscordEvent row they own."""

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from discordbot.models import DiscordEvent, DiscordMessageLog
from discordbot.server_management import channels_service
from events.constants import EVENT_STATE_TRANSITIONS, EventState, SignupAction
from events.models import Event, EventRepeater, EventSignup, SignupLedgerEntry
from events.ready_check_constants import REMOVED_SIGNUP_STATUSES
from events.ready_check_core import cancel_ready_check
from events.signups.capacity import lock_event
from events.signups.ledger import snapshot
from events.signups.recording import _record_leaf, _staff_or_system_actor
from events.signups.reread import _reread_signup
from events.tasks import delete_discord_scheduled_event
from org.permissions import has_org_admin_access
from org.standing import api as standing
from surveys import hooks as survey_hooks
from telemetry.logging import get_logger

logger = get_logger(__name__)


def ensure_discord_event(event: Event) -> "DiscordEvent | None":
    """Auto-create a DiscordEvent row if the org has a discord_server_id.

    This ensures the Discord tab works immediately after event creation
    without waiting for celery tasks to run.
    """
    org = event.organization
    if not org or not org.discord_server_id:
        return None

    de, created = DiscordEvent.objects.get_or_create(
        event=event,
        defaults={"guild_id": org.discord_server_id},
    )
    if created:
        logger.info(
            "discord_event_auto_created",
            system="events",
            subsystem="services",
            event_id=event.pk,
            guild_id=str(org.discord_server_id),
        )
    return de


@transaction.atomic
def cancel_event(event: Event, *, actor: CustomUser | None, reason: str = "") -> Event:
    event = lock_event(event)
    if EventState.CANCELLED not in EVENT_STATE_TRANSITIONS.get(event.state, ()):
        event.transition_state(EventState.CANCELLED)
    signup_actor = _staff_or_system_actor(actor)
    signups = [
        (signup, snapshot(signup))
        for signup in EventSignup.objects.nocache()
        .filter(event=event)
        .exclude(status__in=REMOVED_SIGNUP_STATUSES)
        .select_related("user__base_profile")
        .order_by("pk")
    ]
    cancel_ready_check(event, actor=signup_actor, reason="event_cancelled")
    if event.tournament:
        tournament = event.tournament
        event.tournament = None
        event.save(update_fields=["tournament", "updated_at"])
        tournament.delete()
    event.transition_state(EventState.CANCELLED)
    event.refresh_from_db(from_queryset=Event.objects.nocache().all())
    standing.on_event_closed(event, cancelled=True, source="cancel", actor=actor)
    survey_hooks.closed(event.pk, "cancelled", timezone.now())
    channels_service.on_event_timing_change(event.pk, closed=True)
    for signup, before in signups:
        _reread_signup(signup)
        _record_leaf(
            signup,
            event=event,
            actor=signup_actor,
            action=SignupAction.EVENT_CANCELLED,
            before=before,
            reason=reason,
        )
    try:
        discord_event = event.discord_event
    except DiscordEvent.DoesNotExist:
        discord_event = None
    if discord_event is not None and discord_event.scheduled_event_id:
        guild_id = discord_event.guild_id
        scheduled_event_id = discord_event.scheduled_event_id
        transaction.on_commit(
            lambda: delete_discord_scheduled_event.delay(guild_id, scheduled_event_id)
        )
        # Clearing the id stops the 60s sync_discord_events resurrecting it.
        discord_event.scheduled_event_id = None
        discord_event.save(update_fields=["scheduled_event_id"])
        logger.info(
            "event_cancel_discord_scheduled_event_deleted",
            system="events",
            subsystem="services",
            event_id=event.pk,
            guild_id=discord_event.guild_id,
        )
    return event


class SignupRecordsConflict(Exception):
    """Teardown refused: the event has signup ledger entries."""

    def __init__(self, count: int) -> None:
        super().__init__(f"Event has {count} signup records")
        self.count: int = count


class SignupRecordsPermissionError(PermissionError):
    """Only an organization admin may delete an event with signup records."""


def teardown_event(
    event: Event,
    *,
    actor: CustomUser | None = None,
    confirm_signup_records: bool = False,
) -> None:
    """Delete an event and everything Discord/tournament-related it owns.

    An event with signup ledger entries raises SignupRecordsConflict unless
    confirm_signup_records is set by an org admin actor; the ledger survives.

    Dispatches deletion of the live Discord scheduled event on commit, then
    removes the linked tournament, DiscordEvent (cascades to messages, logs,
    DMs) and legacy message logs, then the event row.
    Shared by EventViewSet (single delete), EventRepeaterViewSet (series delete)
    and sync_future_events' realign, so no path leaves ghost events behind.
    """

    with transaction.atomic():
        event = lock_event(event)
        count = SignupLedgerEntry.objects.filter(event_id=event.pk).count()
        if count:
            if not confirm_signup_records:
                raise SignupRecordsConflict(count)
            if actor is None or not has_org_admin_access(actor, event.organization):
                raise SignupRecordsPermissionError(event.pk)
        standing.on_event_deleted(event, actor=actor)
        survey_hooks.closed(event.pk, "deleted", timezone.now())
        invalidate_after_commit(event)
        if event.tournament:
            tournament = event.tournament
            event.tournament = None
            event.save(update_fields=["tournament", "updated_at"])
            tournament.delete()

        try:
            discord_event = event.discord_event
        except DiscordEvent.DoesNotExist:
            discord_event = None
        if discord_event is not None:
            if discord_event.scheduled_event_id:
                guild_id = discord_event.guild_id
                scheduled_event_id = discord_event.scheduled_event_id
                transaction.on_commit(
                    lambda: delete_discord_scheduled_event.delay(
                        guild_id, scheduled_event_id
                    )
                )
            discord_event.delete()

        DiscordMessageLog.objects.filter(
            source__in=["event_announcement", "event_notice"],
            source_id=event.pk,
        ).delete()

        event.delete()


def teardown_event_repeater(
    repeater: EventRepeater, *, actor: CustomUser | None = None
) -> None:
    """Delete a series after closing its still-active occurrences.

    Active occurrences with any signup or ledger history are cancelled and
    kept; empty ones are torn down so their live Discord scheduled events
    can't come back as ghosts. Completed, in-progress and cancelled
    occurrences stay. Retained rows get Event.event_repeater set to NULL.
    """
    active_states = [
        EventState.UPCOMING,
        EventState.SIGNUPS_OPEN,
        EventState.ROLL_CALL,
    ]
    with transaction.atomic():
        for event in list(
            repeater.events.filter(state__in=active_states).order_by("pk")
        ):
            locked = lock_event(event)
            if locked.state not in active_states:
                continue
            has_signups = EventSignup.objects.nocache().filter(event=locked).exists()
            if has_signups or _has_signup_records(locked.pk):
                cancel_event(locked, actor=actor)
            else:
                teardown_event(locked, actor=actor)
        repeater.delete()


def _has_signup_records(event_id: int) -> bool:
    return SignupLedgerEntry.objects.filter(event_id=event_id).exists()
