"""Populate the on-behalf signup E2E data (tests.data.on_behalf_signups).

Builds org 99, its four members and one event that lets members sign each
other up. The spec's reset endpoint rebuilds them with force=True.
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
from org.models_profiles import PlayerDeadlockProfile
from tests.data.models import TestUser
from tests.data.on_behalf_signups import (
    ON_BEHALF_ACTOR,
    ON_BEHALF_EVENT,
    ON_BEHALF_GUILD_ID,
    ON_BEHALF_HOST,
    ON_BEHALF_INCOMPLETE,
    ON_BEHALF_ORG,
    ON_BEHALF_RANK,
    ON_BEHALF_READY,
    ON_BEHALF_USERS,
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
        pk=ON_BEHALF_ORG.pk,
        defaults={
            "name": ON_BEHALF_ORG.name,
            "description": ON_BEHALF_ORG.description,
            "logo": "",
            "timezone": ON_BEHALF_ORG.timezone,
            "discord_server_id": ON_BEHALF_GUILD_ID,
            "owner": host,
        },
    )
    org.admins.add(host)
    invalidate_obj(org)
    return org


def _ensure_members(org: Organization, users: dict[int, CustomUser]) -> None:
    for data in ON_BEHALF_USERS:
        org_user = ensure_org_user(users[data.pk], org)
        if data.pk == ON_BEHALF_INCOMPLETE.pk:
            PlayerDeadlockProfile.objects.filter(org_user=org_user).delete()
        else:
            PlayerDeadlockProfile.objects.update_or_create(
                org_user=org_user, defaults={"rank": ON_BEHALF_RANK}
            )


@transaction.atomic
def populate_on_behalf_signups_data(force: bool = False) -> None:
    """Create org 99, its members and the open event.

    Users and profiles are reset in place. `force` rebuilds the event and
    its signups.
    """
    print("  Populating on-behalf signup E2E data...")
    users = {data.pk: _ensure_user(data) for data in ON_BEHALF_USERS}
    org = _ensure_org(users[ON_BEHALF_HOST.pk])
    _ensure_members(org, users)
    events = Event.objects.nocache().filter(organization=org)
    if not force and list(events.values_list("name", flat=True)) == [ON_BEHALF_EVENT]:
        return
    delete_events(events)
    host = users[ON_BEHALF_HOST.pk]
    start = timezone.now() + timedelta(days=7)
    fields: dict[str, Any] = {
        "organization": org,
        "name": ON_BEHALF_EVENT,
        "tournament_name": ON_BEHALF_EVENT,
        "description": "On-behalf signup E2E scenario.",
        "scheduled_at": start,
        "ends_at": start + timedelta(hours=3),
        "state": EventState.SIGNUPS_OPEN,
        "allow_user_signups": True,
        "allow_on_behalf_signups": True,
        "auto_approve": True,
        "game_type": GameType.DEADLOCK,
        "require_steam_id": True,
        "require_mmr_verified": False,
        "require_profile_complete": False,
        "discord_announcement": False,
        "discord_mark_interested": False,
        "created_by": host,
        "host": host,
    }
    Event.objects.create(**fields)
    for model in (Event, EventSignup, OrgUser, PlayerDeadlockProfile):
        invalidate_model(model)


def on_behalf_signups_test_data() -> dict[str, Any]:
    """PKs the spec reads (never hardcoded there)."""
    event_pk = (
        Event.objects.nocache()
        .filter(organization_id=ON_BEHALF_ORG.pk, name=ON_BEHALF_EVENT)
        .values_list("pk", flat=True)
        .get()
    )
    return {
        "org_pk": ON_BEHALF_ORG.pk,
        "event_pk": event_pk,
        "host_pk": ON_BEHALF_HOST.pk,
        "actor_pk": ON_BEHALF_ACTOR.pk,
        "ready_pk": ON_BEHALF_READY.pk,
        "ready_name": ON_BEHALF_READY.nickname,
        "incomplete_pk": ON_BEHALF_INCOMPLETE.pk,
        "incomplete_name": ON_BEHALF_INCOMPLETE.nickname,
    }
