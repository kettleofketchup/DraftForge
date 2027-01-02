"""Populate the members-only signup E2E data (tests.data.members_only_signups).

Builds org 96, its two users and one event. The spec's reset endpoint
rebuilds them with force=True.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState
from events.models import Event, EventSignup
from org.models import Organization, OrgUser
from tests.data.members_only_signups import (
    MEMBERS_ONLY_EVENT,
    MEMBERS_ONLY_GUILD_ID,
    MEMBERS_ONLY_HOST,
    MEMBERS_ONLY_ORG,
    MEMBERS_ONLY_OUTSIDER,
    MEMBERS_ONLY_USERS,
)
from tests.data.models import TestUser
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
        pk=MEMBERS_ONLY_ORG.pk,
        defaults={
            "name": MEMBERS_ONLY_ORG.name,
            "description": MEMBERS_ONLY_ORG.description,
            "logo": "",
            "timezone": MEMBERS_ONLY_ORG.timezone,
            "discord_server_id": MEMBERS_ONLY_GUILD_ID,
            "owner": host,
        },
    )
    org.admins.add(host)
    invalidate_obj(org)
    return org


@transaction.atomic
def populate_members_only_signups_data(force: bool = False) -> None:
    """Create org 96, its host, the non-member and the open event.

    Users are reset in place. `force` rebuilds the event and its signups.
    """
    print("  Populating members-only signup E2E data...")
    users = {data.pk: _ensure_user(data) for data in MEMBERS_ONLY_USERS}
    host = users[MEMBERS_ONLY_HOST.pk]
    org = _ensure_org(host)
    OrgUser.objects.filter(organization=org, user_id=MEMBERS_ONLY_OUTSIDER.pk).delete()
    ensure_org_user(host, org)
    events = Event.objects.nocache().filter(organization=org)
    if not force and list(events.values_list("name", flat=True)) == [
        MEMBERS_ONLY_EVENT
    ]:
        return
    delete_events(events)
    start = timezone.now() + timedelta(days=7)
    fields: dict[str, Any] = {
        "organization": org,
        "name": MEMBERS_ONLY_EVENT,
        "tournament_name": MEMBERS_ONLY_EVENT,
        "description": "Members-only signup E2E scenario.",
        "scheduled_at": start,
        "ends_at": start + timedelta(hours=3),
        "state": EventState.SIGNUPS_OPEN,
        "allow_user_signups": True,
        "auto_approve": True,
        "game_type": GameType.DEADLOCK,
        "require_steam_id": False,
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


def members_only_signups_test_data() -> dict[str, Any]:
    """PKs the spec reads (never hardcoded there)."""
    event_pk = (
        Event.objects.nocache()
        .filter(organization_id=MEMBERS_ONLY_ORG.pk, name=MEMBERS_ONLY_EVENT)
        .values_list("pk", flat=True)
        .get()
    )
    return {
        "org_pk": MEMBERS_ONLY_ORG.pk,
        "org_name": MEMBERS_ONLY_ORG.name,
        "host_pk": MEMBERS_ONLY_HOST.pk,
        "event_pk": event_pk,
        "user_pk": MEMBERS_ONLY_OUTSIDER.pk,
    }
