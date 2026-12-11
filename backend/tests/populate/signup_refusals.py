"""Populate the actionable signup refusal E2E data (tests.data.signup_refusals).

populate_signup_refusals_data creates org 91, its host and players, and one
event per admission scenario. It only touches this feature's rows, so a reset
never disturbs another spec. signup_refusals_test_data is the lookup the spec
reads.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.cache_utils import invalidate_model, invalidate_obj
from app.models import CustomUser, GameType
from events.constants import EventState
from events.models import Event, EventSignup
from org.models import Organization, OrgUser, PlayerDotaProfile
from tests.data.models import TestUser
from tests.data.signup_refusals import (
    EVENT_MANUAL,
    EVENT_MEMBERS_ONLY,
    EVENT_PENDING,
    EVENT_REFUSE_FIXABLE,
    EVENT_REFUSE_MODAL,
    EVENT_REFUSE_MULTI,
    SIGNUP_REFUSALS_CHANNEL_ID,
    SIGNUP_REFUSALS_CHANNEL_LABEL,
    SIGNUP_REFUSALS_EVENTS,
    SIGNUP_REFUSALS_FIXER,
    SIGNUP_REFUSALS_GUILD_ID,
    SIGNUP_REFUSALS_HOST,
    SIGNUP_REFUSALS_MANUAL,
    SIGNUP_REFUSALS_MIN_MMR,
    SIGNUP_REFUSALS_MODAL,
    SIGNUP_REFUSALS_MULTI,
    SIGNUP_REFUSALS_MULTI_MMR,
    SIGNUP_REFUSALS_NON_MEMBERS,
    SIGNUP_REFUSALS_ORG,
    SIGNUP_REFUSALS_OUTSIDER,
    SIGNUP_REFUSALS_PENDING,
    SIGNUP_REFUSALS_USERS,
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
        pk=SIGNUP_REFUSALS_ORG.pk,
        defaults={
            "name": SIGNUP_REFUSALS_ORG.name,
            "description": SIGNUP_REFUSALS_ORG.description,
            "logo": "",
            "timezone": SIGNUP_REFUSALS_ORG.timezone,
            "discord_server_id": SIGNUP_REFUSALS_GUILD_ID,
            "owner": host,
        },
    )
    org.admins.add(host)
    invalidate_obj(org)
    return org


def _declare_low_rank(org_user: OrgUser) -> None:
    PlayerDotaProfile.objects.filter(org_user=org_user).delete()
    PlayerDotaProfile.objects.create(
        org_user=org_user,
        rank_status="active",
        rank_declared_at=timezone.now(),
        rank_medal="Herald 1",
        mmr=SIGNUP_REFUSALS_MULTI_MMR,
        pos_1=True,
        pos_2=True,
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
        "description": "Actionable signup refusal E2E scenario.",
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
def populate_signup_refusals_data(force: bool = False) -> None:
    """Create the refusal org, users and one event per admission scenario.

    Users are reset in place. `force` rebuilds the events and their signups.
    """
    print("  Populating signup refusal E2E data...")
    users = {data.pk: _ensure_user(data) for data in SIGNUP_REFUSALS_USERS}
    host = users[SIGNUP_REFUSALS_HOST.pk]
    org = _ensure_org(host)
    OrgUser.objects.filter(
        organization=org, user_id__in=SIGNUP_REFUSALS_NON_MEMBERS
    ).delete()
    org_users = {
        pk: ensure_org_user(user, org)
        for pk, user in users.items()
        if pk not in SIGNUP_REFUSALS_NON_MEMBERS
    }
    _declare_low_rank(org_users[SIGNUP_REFUSALS_MULTI.pk])

    events = Event.objects.nocache().filter(
        organization=org, name__in=SIGNUP_REFUSALS_EVENTS
    )
    if force:
        delete_events(events)
    elif events.count() == len(SIGNUP_REFUSALS_EVENTS):
        return
    else:
        delete_events(events)

    refuse = "refuse"
    _event(
        org,
        host,
        EVENT_REFUSE_MULTI,
        game_type=GameType.DOTA2,
        ineligible_signup_handling=refuse,
        require_mmr_verified=True,
        require_profile_complete=True,
        min_mmr=SIGNUP_REFUSALS_MIN_MMR,
        refusal_fix_channel_id=SIGNUP_REFUSALS_CHANNEL_ID,
        refusal_fix_label=SIGNUP_REFUSALS_CHANNEL_LABEL,
    )
    _event(
        org,
        host,
        EVENT_REFUSE_FIXABLE,
        ineligible_signup_handling=refuse,
        require_profile_complete=True,
        refusal_fix_host_fallback=False,
    )
    _event(org, host, EVENT_PENDING, require_profile_complete=True)
    _event(org, host, EVENT_MANUAL, auto_approve=False)
    _event(
        org,
        host,
        EVENT_REFUSE_MODAL,
        ineligible_signup_handling=refuse,
        require_steam_id=True,
        require_profile_complete=True,
        refusal_fix_channel_id=SIGNUP_REFUSALS_CHANNEL_ID,
        refusal_fix_label=SIGNUP_REFUSALS_CHANNEL_LABEL,
        refusal_fix_host_fallback=False,
    )
    _event(org, host, EVENT_MEMBERS_ONLY)
    for model in (Event, EventSignup, OrgUser, PlayerDotaProfile):
        invalidate_model(model)
    print(f"    Created {len(SIGNUP_REFUSALS_EVENTS)} refusal scenario events")


def signup_refusals_test_data() -> dict[str, Any]:
    """PKs the spec looks up by scenario (never hardcoded there)."""
    events = dict(
        Event.objects.nocache()
        .filter(organization_id=SIGNUP_REFUSALS_ORG.pk)
        .values_list("name", "pk")
    )
    return {
        "org_pk": SIGNUP_REFUSALS_ORG.pk,
        "host_pk": SIGNUP_REFUSALS_HOST.pk,
        "channel_id": SIGNUP_REFUSALS_CHANNEL_ID,
        "guild_id": SIGNUP_REFUSALS_GUILD_ID,
        "channel_label": SIGNUP_REFUSALS_CHANNEL_LABEL,
        "scenarios": {
            "multi": {
                "event_pk": events[EVENT_REFUSE_MULTI],
                "user_pk": SIGNUP_REFUSALS_MULTI.pk,
            },
            "fixable": {
                "event_pk": events[EVENT_REFUSE_FIXABLE],
                "user_pk": SIGNUP_REFUSALS_FIXER.pk,
            },
            "pending": {
                "event_pk": events[EVENT_PENDING],
                "user_pk": SIGNUP_REFUSALS_PENDING.pk,
            },
            "manual": {
                "event_pk": events[EVENT_MANUAL],
                "user_pk": SIGNUP_REFUSALS_MANUAL.pk,
            },
            "modal": {
                "event_pk": events[EVENT_REFUSE_MODAL],
                "user_pk": SIGNUP_REFUSALS_MODAL.pk,
            },
            "members_only": {
                "event_pk": events[EVENT_MEMBERS_ONLY],
                "user_pk": SIGNUP_REFUSALS_OUTSIDER.pk,
            },
        },
    }
