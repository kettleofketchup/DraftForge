"""Populate the member RSVP restriction E2E data (tests.data.rsvp_restrictions).

populate_rsvp_restrictions_data creates org 93, its owner, one restricted and
one unrestricted member, and one ``maybe_only`` event. It only touches this
feature's rows. rsvp_restrictions_test_data is the lookup the spec reads.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState, RestrictedMemberPolicy
from events.models import Event, EventSignup
from org.models import MemberRsvpRestriction, Organization, OrgUser
from tests.data.models import TestUser
from tests.data.rsvp_restrictions import (
    EVENT_MAYBE_ONLY,
    RSVP_RESTRICTIONS_HOST,
    RSVP_RESTRICTIONS_MEMBER,
    RSVP_RESTRICTIONS_ORG,
    RSVP_RESTRICTIONS_REASON,
    RSVP_RESTRICTIONS_RESTRICTED,
    RSVP_RESTRICTIONS_USERS,
)
from tests.populate.utils import delete_events, ensure_org_user
from user.models import PositionsModel


def _ensure_user(data: TestUser) -> CustomUser:
    user = CustomUser.objects.filter(pk=data.pk).first()
    if user is None:
        user = CustomUser(pk=data.pk, positions=PositionsModel.objects.create())
        user.set_unusable_password()
    user.username = data.username
    user.nickname = data.nickname
    user.discordId = data.discord_id
    user.save()
    return user


def _ensure_org(host: CustomUser) -> Organization:
    org, _ = Organization.objects.update_or_create(
        pk=RSVP_RESTRICTIONS_ORG.pk,
        defaults={
            "name": RSVP_RESTRICTIONS_ORG.name,
            "description": RSVP_RESTRICTIONS_ORG.description,
            "logo": "",
            "timezone": RSVP_RESTRICTIONS_ORG.timezone,
            "owner": host,
        },
    )
    org.admins.add(host)
    invalidate_obj(org)
    return org


@transaction.atomic
def populate_rsvp_restrictions_data(force: bool = False) -> None:
    """Reset the users and restrictions; `force` also rebuilds the event."""
    print("  Populating RSVP restriction E2E data...")
    users = {data.pk: _ensure_user(data) for data in RSVP_RESTRICTIONS_USERS}
    host = users[RSVP_RESTRICTIONS_HOST.pk]
    org = _ensure_org(host)
    org_users = {pk: ensure_org_user(user, org) for pk, user in users.items()}

    MemberRsvpRestriction.objects.filter(org_user__organization=org).delete()
    MemberRsvpRestriction.objects.create(
        org_user=org_users[RSVP_RESTRICTIONS_RESTRICTED.pk],
        reason=RSVP_RESTRICTIONS_REASON,
        created_by=host,
    )

    events = Event.objects.nocache().filter(organization=org, name=EVENT_MAYBE_ONLY)
    if force or events.count() != 1:
        delete_events(events)
        start = timezone.now() + timedelta(days=7)
        Event.objects.create(
            organization=org,
            name=EVENT_MAYBE_ONLY,
            description="RSVP restriction E2E scenario.",
            scheduled_at=start,
            ends_at=start + timedelta(hours=3),
            state=EventState.SIGNUPS_OPEN,
            allow_user_signups=True,
            auto_approve=True,
            game_type=GameType.DEADLOCK,
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY,
            discord_announcement=False,
            discord_mark_interested=False,
            created_by=host,
            host=host,
        )
    for model in (Event, EventSignup, OrgUser, MemberRsvpRestriction):
        invalidate_model(model)


def rsvp_restrictions_test_data() -> dict[str, Any]:
    """PKs the spec looks up (never hardcoded there)."""
    event_pk = (
        Event.objects.nocache()
        .filter(organization_id=RSVP_RESTRICTIONS_ORG.pk, name=EVENT_MAYBE_ONLY)
        .values_list("pk", flat=True)
        .get()
    )
    return {
        "org_pk": RSVP_RESTRICTIONS_ORG.pk,
        "host_pk": RSVP_RESTRICTIONS_HOST.pk,
        "restricted_pk": RSVP_RESTRICTIONS_RESTRICTED.pk,
        "member_pk": RSVP_RESTRICTIONS_MEMBER.pk,
        "event_pk": event_pk,
    }
