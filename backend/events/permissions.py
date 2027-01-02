"""Event permission helpers."""

from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db.models import Q, QuerySet

from app.models import CustomUser
from events.models import Event
from league.permissions import has_league_staff_access
from org.discord_sync.access import is_departed_org_member
from org.models import OrgUser
from org.permissions import has_org_staff_access


def has_org_or_league_staff_access(
    user: CustomUser | AnonymousUser | None, event: Any
) -> bool:
    """Org staff for event.organization, or league staff for event.tournament_league."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if has_org_staff_access(user, event.organization):
        return True
    if is_departed_org_member(user, event.organization_id):
        return False
    if event.tournament_league_id and has_league_staff_access(
        user, event.tournament_league
    ):
        return True
    return False


def series_admin_events(user_id: int) -> QuerySet[Event]:
    """Event-local grants, valid only while still assigned and an active member."""
    memberships = (
        OrgUser.objects.nocache().active().filter(user_id=user_id, user__is_active=True)
    )
    return (
        Event.objects.nocache()
        .filter(
            series_admins=user_id,
            organization_id__in=memberships.values("organization_id"),
        )
        .filter(Q(host_id=user_id) | Q(helpers=user_id))
    )


def has_series_admin_access(
    user: CustomUser | AnonymousUser | None, event: Any
) -> bool:
    """An inherited grant applies only to the individual event."""
    return bool(
        user
        and user.is_authenticated
        and isinstance(event, Event)
        and event.pk
        and series_admin_events(user.pk).filter(pk=event.pk).exists()
    )


def has_event_staff_access(user: CustomUser | AnonymousUser | None, event: Any) -> bool:
    """Org or league staff, or an admin inherited by this event at creation."""
    return has_org_or_league_staff_access(user, event) or has_series_admin_access(
        user, event
    )


def has_event_operator_access(
    user: CustomUser | AnonymousUser | None, event: Any
) -> bool:
    """Event staff, the event host, or one of the event's helpers."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if has_org_or_league_staff_access(user, event):
        return True
    if is_departed_org_member(user, event.organization_id):
        return False
    if event.host_id is not None and event.host_id == user.pk:
        return True
    return event.helpers.nocache().filter(pk=user.pk).exists()
