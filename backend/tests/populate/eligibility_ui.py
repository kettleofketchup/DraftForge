"""Populate the event eligibility UI E2E data (tests.data.eligibility_ui).

populate_eligibility_ui_data creates org 95, its host and players, and one
event per scenario, and resets the org's event defaults. It only touches this
feature's rows. eligibility_ui_test_data is the lookup the spec reads.
"""

from datetime import time, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState
from events.models import Event, EventRepeater, EventSignup, OrgEventDefaults
from org.models import Organization, OrgUser
from tests.data.eligibility_ui import (
    ELIGIBILITY_UI_CHANNEL_ID,
    ELIGIBILITY_UI_CHANNEL_LABEL,
    ELIGIBILITY_UI_EVENTS,
    ELIGIBILITY_UI_FRIEND_ID,
    ELIGIBILITY_UI_GUILD_ID,
    ELIGIBILITY_UI_HOST,
    ELIGIBILITY_UI_ORG,
    ELIGIBILITY_UI_PENDING,
    ELIGIBILITY_UI_REFUSED,
    ELIGIBILITY_UI_SERIES,
    ELIGIBILITY_UI_USERS,
    EVENT_PENDING_APPROVAL,
    EVENT_REFUSE_FRIEND_ID,
    EVENT_REFUSE_HELP,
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
        pk=ELIGIBILITY_UI_ORG.pk,
        defaults={
            "name": ELIGIBILITY_UI_ORG.name,
            "description": ELIGIBILITY_UI_ORG.description,
            "logo": "",
            "timezone": ELIGIBILITY_UI_ORG.timezone,
            "discord_server_id": ELIGIBILITY_UI_GUILD_ID,
            "owner": host,
        },
    )
    org.admins.add(host)
    invalidate_obj(org)
    return org


def _reset_series(org: Organization, host: CustomUser) -> None:
    EventRepeater.objects.nocache().filter(organization=org).delete()
    EventRepeater.objects.create(
        organization=org,
        name=ELIGIBILITY_UI_SERIES,
        tournament_name=ELIGIBILITY_UI_SERIES,
        frequency="weekly",
        starts_at=(timezone.now() + timedelta(days=7)).date(),
        time_of_day=time(20, 0),
        day_of_week=1,
        timezone="UTC",
        is_active=False,
        created_by=host,
    )


def _event(
    org: Organization,
    host: CustomUser,
    name: str,
    **settings: Any,
) -> Event:
    start = timezone.now() + timedelta(days=7)
    fields: dict[str, Any] = {
        "organization": org,
        "name": name,
        "tournament_name": name,
        "description": "Event eligibility UI E2E scenario.",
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
        **settings,
    }
    return Event.objects.create(**fields)


@transaction.atomic
def populate_eligibility_ui_data(force: bool = False) -> None:
    """Create the eligibility org, users, series, events and event defaults.

    Users, the series and org defaults are reset in place. `force` rebuilds the events and
    their signups.
    """
    print("  Populating event eligibility UI E2E data...")
    users = {data.pk: _ensure_user(data) for data in ELIGIBILITY_UI_USERS}
    host = users[ELIGIBILITY_UI_HOST.pk]
    org = _ensure_org(host)
    for user in users.values():
        ensure_org_user(user, org)
    OrgEventDefaults.objects.filter(organization=org).delete()
    _reset_series(org, host)

    events = Event.objects.nocache().filter(
        organization=org, name__in=ELIGIBILITY_UI_EVENTS
    )
    if not force and events.count() == len(ELIGIBILITY_UI_EVENTS):
        return
    delete_events(events)

    refuse = "refuse"
    _event(
        org,
        host,
        EVENT_REFUSE_HELP,
        ineligible_signup_handling=refuse,
        require_profile_complete=True,
        refusal_fix_channel_id=ELIGIBILITY_UI_CHANNEL_ID,
        refusal_fix_label=ELIGIBILITY_UI_CHANNEL_LABEL,
        refusal_fix_host_fallback=True,
    )
    _event(
        org,
        host,
        EVENT_REFUSE_FRIEND_ID,
        ineligible_signup_handling=refuse,
        require_steam_id=True,
        require_profile_complete=True,
    )
    _event(org, host, EVENT_PENDING_APPROVAL, require_profile_complete=True)
    for model in (Event, EventRepeater, EventSignup, OrgUser, OrgEventDefaults):
        invalidate_model(model)
    print(f"    Created {len(ELIGIBILITY_UI_EVENTS)} eligibility scenario events")


def eligibility_ui_test_data() -> dict[str, Any]:
    """PKs the spec looks up by scenario (never hardcoded there)."""
    events = dict(
        Event.objects.nocache()
        .filter(organization_id=ELIGIBILITY_UI_ORG.pk)
        .values_list("name", "pk")
    )
    return {
        "org_pk": ELIGIBILITY_UI_ORG.pk,
        "host_pk": ELIGIBILITY_UI_HOST.pk,
        "guild_id": ELIGIBILITY_UI_GUILD_ID,
        "channel_id": ELIGIBILITY_UI_CHANNEL_ID,
        "channel_label": ELIGIBILITY_UI_CHANNEL_LABEL,
        "series_pk": EventRepeater.objects.nocache()
        .get(organization_id=ELIGIBILITY_UI_ORG.pk)
        .pk,
        "scenarios": {
            "refused": {
                "event_pk": events[EVENT_REFUSE_HELP],
                "user_pk": ELIGIBILITY_UI_REFUSED.pk,
            },
            "friend_id": {
                "event_pk": events[EVENT_REFUSE_FRIEND_ID],
                "user_pk": ELIGIBILITY_UI_FRIEND_ID.pk,
            },
            "pending": {
                "event_pk": events[EVENT_PENDING_APPROVAL],
                "user_pk": ELIGIBILITY_UI_PENDING.pk,
            },
        },
    }
