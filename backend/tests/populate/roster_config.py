"""Populate the roster configuration UI E2E data (tests.data.roster_config).

Builds org 103, its owner, a series and an upcoming event, and resets the
org's event defaults. The spec's reset endpoint rebuilds them with force=True.
"""

from datetime import time, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState
from events.models import Event, EventRepeater, OrgEventDefaults
from org.models import Organization
from tests.data.roster_config import (
    ROSTER_CONFIG_EVENT,
    ROSTER_CONFIG_GUILD_ID,
    ROSTER_CONFIG_ORG,
    ROSTER_CONFIG_OWNER,
    ROSTER_CONFIG_SERIES,
)
from tests.populate.utils import delete_events, ensure_org_user
from user.models import PositionsModel


def _ensure_owner() -> CustomUser:
    data = ROSTER_CONFIG_OWNER
    user = CustomUser.objects.filter(pk=data.pk).first()
    if user is None:
        user = CustomUser(pk=data.pk, positions=PositionsModel.objects.create())
        user.set_unusable_password()
    user.username = data.username
    user.nickname = data.nickname
    user.discordId = data.discord_id
    user.save()
    return user


def _ensure_org(owner: CustomUser) -> Organization:
    org, _ = Organization.objects.update_or_create(
        pk=ROSTER_CONFIG_ORG.pk,
        defaults={
            "name": ROSTER_CONFIG_ORG.name,
            "description": ROSTER_CONFIG_ORG.description,
            "logo": "",
            "timezone": ROSTER_CONFIG_ORG.timezone,
            "discord_server_id": ROSTER_CONFIG_GUILD_ID,
            "owner": owner,
        },
    )
    org.admins.add(owner)
    ensure_org_user(owner, org)
    invalidate_obj(org)
    return org


def _is_current(org: Organization) -> bool:
    events = Event.objects.nocache().filter(organization=org)
    series = EventRepeater.objects.nocache().filter(organization=org)
    return list(events.values_list("name", flat=True)) == [
        ROSTER_CONFIG_EVENT
    ] and list(series.values_list("name", flat=True)) == [ROSTER_CONFIG_SERIES]


def _rebuild(org: Organization, owner: CustomUser) -> None:
    delete_events(Event.objects.nocache().filter(organization=org))
    EventRepeater.objects.nocache().filter(organization=org).delete()
    OrgEventDefaults.objects.nocache().filter(organization=org).delete()
    EventRepeater.objects.create(
        organization=org,
        name=ROSTER_CONFIG_SERIES,
        tournament_name=ROSTER_CONFIG_SERIES,
        frequency="weekly",
        starts_at=(timezone.now() + timedelta(days=7)).date(),
        time_of_day=time(20, 0),
        day_of_week=1,
        timezone="America/New_York",
        is_active=False,
        created_by=owner,
    )
    start = timezone.now() + timedelta(days=7)
    fields: dict[str, Any] = {
        "organization": org,
        "name": ROSTER_CONFIG_EVENT,
        "tournament_name": ROSTER_CONFIG_EVENT,
        "description": "Roster configuration E2E scenario.",
        "scheduled_at": start,
        "ends_at": start + timedelta(hours=3),
        "state": EventState.UPCOMING,
        "max_players": 10,
        "discord_announcement": False,
        "discord_mark_interested": False,
        "created_by": owner,
        "host": owner,
    }
    Event.objects.create(**fields)


@transaction.atomic
def populate_roster_config_data(force: bool = False) -> None:
    """Create org 103, its owner, the series and the event.

    `force` rebuilds the series, the event and the org's event defaults.
    """
    print("  Populating roster config E2E data...")
    owner = _ensure_owner()
    org = _ensure_org(owner)
    if not force and _is_current(org):
        return
    _rebuild(org, owner)
    for model in (Event, EventRepeater, OrgEventDefaults):
        invalidate_model(model)


def roster_config_test_data() -> dict[str, Any]:
    """PKs the spec reads (never hardcoded there)."""
    org = ROSTER_CONFIG_ORG.pk
    return {
        "org_pk": org,
        "owner_pk": ROSTER_CONFIG_OWNER.pk,
        "event_pk": Event.objects.nocache()
        .filter(organization_id=org, name=ROSTER_CONFIG_EVENT)
        .values_list("pk", flat=True)
        .get(),
        "series_pk": EventRepeater.objects.nocache()
        .filter(organization_id=org, name=ROSTER_CONFIG_SERIES)
        .values_list("pk", flat=True)
        .get(),
    }
