"""Populate the staff placement override E2E data (tests.data.staff_placement).

Builds org 97, its three users and one members-only event that requires a
Steam ID. The spec's reset endpoint rebuilds them with force=True.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState, MembershipRequirement
from events.models import Event, EventSignup
from org.models import Organization, OrgUser
from tests.data.models import TestUser
from tests.data.staff_placement import (
    STAFF_PLACEMENT_EVENT,
    STAFF_PLACEMENT_HOST,
    STAFF_PLACEMENT_MEMBER,
    STAFF_PLACEMENT_ORG,
    STAFF_PLACEMENT_OUTSIDER,
    STAFF_PLACEMENT_USERS,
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
    user.steamid = data.get_steam_id_64()
    user.steam_account_id = data.get_steam_account_id()
    user.save()
    return user


def _ensure_org(host: CustomUser) -> Organization:
    org, _ = Organization.objects.update_or_create(
        pk=STAFF_PLACEMENT_ORG.pk,
        defaults={
            "name": STAFF_PLACEMENT_ORG.name,
            "description": STAFF_PLACEMENT_ORG.description,
            "logo": "",
            "timezone": STAFF_PLACEMENT_ORG.timezone,
            "owner": host,
        },
    )
    org.admins.add(host)
    invalidate_obj(org)
    return org


@transaction.atomic
def populate_staff_placement_data(force: bool = False) -> None:
    """Create org 97, its users and the open event.

    Users and memberships are reset in place. `force` rebuilds the event and
    its signups.
    """
    print("  Populating staff placement override E2E data...")
    users = {data.pk: _ensure_user(data) for data in STAFF_PLACEMENT_USERS}
    host = users[STAFF_PLACEMENT_HOST.pk]
    org = _ensure_org(host)
    OrgUser.objects.filter(
        organization=org, user_id=STAFF_PLACEMENT_OUTSIDER.pk
    ).delete()
    ensure_org_user(host, org)
    ensure_org_user(users[STAFF_PLACEMENT_MEMBER.pk], org)
    events = Event.objects.nocache().filter(organization=org)
    if not force and list(events.values_list("name", flat=True)) == [
        STAFF_PLACEMENT_EVENT
    ]:
        return
    delete_events(events)
    start = timezone.now() + timedelta(days=7)
    fields: dict[str, Any] = {
        "organization": org,
        "name": STAFF_PLACEMENT_EVENT,
        "tournament_name": STAFF_PLACEMENT_EVENT,
        "description": "Staff placement E2E scenario.",
        "scheduled_at": start,
        "ends_at": start + timedelta(hours=3),
        "state": EventState.SIGNUPS_OPEN,
        "allow_user_signups": True,
        "auto_approve": True,
        "game_type": GameType.DOTA2,
        "membership_requirement": MembershipRequirement.ORG_MEMBER,
        "require_steam_id": True,
        "require_mmr_verified": False,
        "require_profile_complete": False,
        "discord_announcement": False,
        "discord_mark_interested": False,
        "created_by": host,
        "host": host,
    }
    Event.objects.create(**fields)
    for model in (Event, EventSignup, OrgUser):
        invalidate_model(model)


def staff_placement_test_data() -> dict[str, Any]:
    """PKs the spec reads (never hardcoded there)."""
    event_pk = (
        Event.objects.nocache()
        .filter(organization_id=STAFF_PLACEMENT_ORG.pk, name=STAFF_PLACEMENT_EVENT)
        .values_list("pk", flat=True)
        .get()
    )
    return {
        "org_pk": STAFF_PLACEMENT_ORG.pk,
        "host_pk": STAFF_PLACEMENT_HOST.pk,
        "event_pk": event_pk,
        "member_pk": STAFF_PLACEMENT_MEMBER.pk,
        "member_username": STAFF_PLACEMENT_MEMBER.username,
        "outsider_pk": STAFF_PLACEMENT_OUTSIDER.pk,
        "outsider_username": STAFF_PLACEMENT_OUTSIDER.username,
    }
