"""The events a viewer runs through an organization or league role."""

from datetime import datetime, timedelta
from typing import Any, Final

from django.contrib.auth.models import AnonymousUser
from django.db.models import (
    BooleanField,
    Case,
    Count,
    DurationField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Value,
    When,
)

from app.models import CustomUser
from events.constants import EventState, SignupStatus
from events.models import Event
from events.serializers import ManagedEventSerializer
from events.signups.capacity import with_signup_counts
from league.models import League
from league.permissions import league_staff_q
from org.discord_sync.access import not_departed_q
from org.feature_keys import FeatureKey
from org.models import Organization, OrgFeature
from org.permissions import org_admin_q, org_staff_q

NOT_STARTED_STATES: Final[tuple[str, ...]] = (
    EventState.UPCOMING,
    EventState.SIGNUPS_OPEN,
    EventState.ROLL_CALL,
)
MANAGED_STATES: Final[tuple[str, ...]] = (*NOT_STARTED_STATES, EventState.IN_PROGRESS)
MANAGED_EVENTS_LIMIT: Final = 5
CREATE_ORGANIZATIONS_LIMIT: Final = 50

_PENDING = ~Q(state=EventState.IN_PROGRESS) & (
    Q(signups__status=SignupStatus.PENDING_APPROVAL)
    | Q(signups__status=SignupStatus.RSVP, auto_approve=False)
)


def _is_overdue(event: Event, now: datetime) -> bool:
    if event.state == EventState.IN_PROGRESS:
        return event.ends_at is not None and event.ends_at <= now
    return event.scheduled_at <= now


def _tier(now: datetime) -> Case:
    """Lower needs attention sooner; expects a pending_count annotation."""
    day = timedelta(hours=24)
    return Case(
        When(
            state__in=NOT_STARTED_STATES,
            scheduled_at__range=(now - day, now + day),
            then=Value(0),
        ),
        When(
            Q(ends_at__lte=now)
            | Q(state=EventState.ROLL_CALL)
            | Q(state=EventState.IN_PROGRESS, scheduled_at__gte=now - day),
            then=Value(1),
        ),
        When(pending_count__gt=0, then=Value(2)),
        default=Value(3),
    )


def _distance(now: datetime) -> Case:
    return Case(
        When(scheduled_at__gte=now, then=F("scheduled_at") - Value(now)),
        default=Value(now) - F("scheduled_at"),
        output_field=DurationField(),
    )


def _managed_events(
    uid: int, org_ids: set[int], league_ids: set[int], now: datetime
) -> tuple[list[Event], bool]:
    scope = Q(organization_id__in=org_ids) | (
        Q(tournament_league_id__in=league_ids) & not_departed_q(uid, "organization_id")
    )
    events = (
        Event.objects.filter(scope, state__in=MANAGED_STATES)
        .select_related("organization")
        .annotate(
            completion_awards_points=Exists(
                OrgFeature.objects.filter(
                    organization_id=OuterRef("organization_id"),
                    feature=FeatureKey.CONTRIBUTIONS,
                    enabled=True,
                )
            )
        )
    )
    rows = list(
        with_signup_counts(events)
        .annotate(pending_count=Count("signups", filter=_PENDING))
        .order_by(_tier(now), _distance(now), "pk")
        .nocache()[: MANAGED_EVENTS_LIMIT + 1]
    )
    return rows[:MANAGED_EVENTS_LIMIT], len(rows) > MANAGED_EVENTS_LIMIT


def managed_events_payload(
    user: CustomUser | AnonymousUser, now: datetime
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "viewer_pk": user.pk,
        "has_role": False,
        "events": [],
        "has_more": False,
        "list_organization": None,
        "create_organizations": [],
    }
    # The internal service principal is authenticated but is not a CustomUser.
    if not isinstance(user, CustomUser):
        return payload

    orgs = list(
        Organization.objects.filter(org_staff_q(user.pk))
        .annotate(
            viewer_is_admin=ExpressionWrapper(
                org_admin_q(user.pk), output_field=BooleanField()
            )
        )
        .order_by("name", "pk")
        .values_list("pk", "name", "viewer_is_admin")
        .nocache()
    )
    leagues = list(
        League.objects.filter(league_staff_q(user.pk))
        .values_list("pk", "organization_id")
        .nocache()
    )
    if not orgs and not leagues:
        return payload

    org_ids = {pk for pk, _, _ in orgs}
    admin_org_ids = {pk for pk, _, is_admin in orgs if is_admin}
    site_admin = user.is_staff or user.is_superuser
    events, has_more = _managed_events(user.pk, org_ids, {pk for pk, _ in leagues}, now)
    for event in events:
        event.is_overdue = _is_overdue(event, now)
        event.user_can_edit = site_admin or event.organization_id in org_ids
        event.user_can_manage_event_staff = (
            site_admin or event.organization_id in admin_org_ids
        )

    scope_orgs = org_ids | {org_id for _, org_id in leagues}
    payload.update(
        has_role=True,
        events=ManagedEventSerializer(events, many=True).data,
        has_more=has_more,
        list_organization=next(iter(scope_orgs)) if len(scope_orgs) == 1 else None,
        create_organizations=[
            {"id": pk, "name": name}
            for pk, name, _ in orgs[:CREATE_ORGANIZATIONS_LIMIT]
        ],
    )
    return payload
