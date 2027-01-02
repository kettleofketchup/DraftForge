"""Populate the sign-up window E2E data (tests.data.signup_windows).

Reset-only: the spec's reset endpoint rebuilds org 94, its users and two
events; populate-all does not run it.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState, SignupCloseMode
from events.models import Event, EventSignup
from org.contributions.kinds import ContributionKind
from org.feature_keys import FeatureKey
from org.models import ContributionEntry, Organization, OrgFeature, OrgUser
from org.standing import ledger
from tests.data.models import TestUser
from tests.data.signup_windows import (
    EVENT_EARLY,
    EVENT_LATE,
    SIGNUP_WINDOWS_CONTRIBUTOR,
    SIGNUP_WINDOWS_CONTRIBUTOR_LEAD_MINUTES,
    SIGNUP_WINDOWS_CONTRIBUTOR_POINTS,
    SIGNUP_WINDOWS_EVENTS,
    SIGNUP_WINDOWS_HOST,
    SIGNUP_WINDOWS_LATE,
    SIGNUP_WINDOWS_MEMBER,
    SIGNUP_WINDOWS_NORMAL_OPENS_IN_HOURS,
    SIGNUP_WINDOWS_ORG,
    SIGNUP_WINDOWS_STAFF_LEAD_MINUTES,
    SIGNUP_WINDOWS_USERS,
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
        pk=SIGNUP_WINDOWS_ORG.pk,
        defaults={
            "name": SIGNUP_WINDOWS_ORG.name,
            "description": SIGNUP_WINDOWS_ORG.description,
            "logo": "",
            "timezone": SIGNUP_WINDOWS_ORG.timezone,
            "owner": host,
        },
    )
    org.admins.add(host)
    OrgFeature.objects.update_or_create(
        organization=org,
        feature=str(FeatureKey.CONTRIBUTIONS),
        defaults={"enabled": True},
    )
    invalidate_obj(org)
    return org


def _event(org: Organization, host: CustomUser, name: str, **settings: Any) -> Event:
    start = timezone.now() + timedelta(days=7)
    fields: dict[str, Any] = {
        "organization": org,
        "name": name,
        "description": "Sign-up window E2E scenario.",
        "scheduled_at": start,
        "ends_at": start + timedelta(hours=3),
        "state": EventState.SIGNUPS_OPEN,
        "allow_user_signups": True,
        "auto_approve": True,
        "game_type": GameType.DEADLOCK,
        "discord_announcement": False,
        "discord_post_signups": False,
        "discord_mark_interested": False,
        "created_by": host,
        "host": host,
        **settings,
    }
    return Event.objects.create(**fields)


@transaction.atomic
def populate_signup_windows_data() -> None:
    """Rebuild org 94's users, contribution points and both events."""
    print("  Populating sign-up window E2E data...")
    users = {data.pk: _ensure_user(data) for data in SIGNUP_WINDOWS_USERS}
    host = users[SIGNUP_WINDOWS_HOST.pk]
    org = _ensure_org(host)
    for user in users.values():
        ensure_org_user(user, org)
    ContributionEntry.objects.filter(organization=org).delete()
    ledger.award(
        org=org,
        user=users[SIGNUP_WINDOWS_CONTRIBUTOR.pk],
        kind=ContributionKind.MANUAL,
        points=SIGNUP_WINDOWS_CONTRIBUTOR_POINTS,
        occurred_at=timezone.now() - timedelta(days=30),
    )
    delete_events(
        Event.objects.nocache().filter(organization=org, name__in=SIGNUP_WINDOWS_EVENTS)
    )
    _event(
        org,
        host,
        EVENT_EARLY,
        signups_open_at=timezone.now()
        + timedelta(hours=SIGNUP_WINDOWS_NORMAL_OPENS_IN_HOURS),
        staff_signup_lead_minutes=SIGNUP_WINDOWS_STAFF_LEAD_MINUTES,
        contributor_signup_lead_minutes=SIGNUP_WINDOWS_CONTRIBUTOR_LEAD_MINUTES,
    )
    late_start = timezone.now() - timedelta(minutes=30)
    _event(
        org,
        host,
        EVENT_LATE,
        state=EventState.ROLL_CALL,
        scheduled_at=late_start,
        ends_at=late_start + timedelta(days=1),
        signups_open_at=late_start - timedelta(days=2),
        signup_close_mode=SignupCloseMode.END,
    )
    for model in (Event, EventSignup, OrgUser, ContributionEntry):
        invalidate_model(model)
    print(f"    Created {len(SIGNUP_WINDOWS_EVENTS)} sign-up window events")


def signup_windows_test_data() -> dict[str, Any]:
    """PKs the spec looks up by scenario (never hardcoded there)."""
    events = dict(
        Event.objects.nocache()
        .filter(organization_id=SIGNUP_WINDOWS_ORG.pk)
        .values_list("name", "pk")
    )
    return {
        "org_pk": SIGNUP_WINDOWS_ORG.pk,
        "host_pk": SIGNUP_WINDOWS_HOST.pk,
        "contributor_pk": SIGNUP_WINDOWS_CONTRIBUTOR.pk,
        "member_pk": SIGNUP_WINDOWS_MEMBER.pk,
        "late_pk": SIGNUP_WINDOWS_LATE.pk,
        "early_event_pk": events[EVENT_EARLY],
        "late_event_pk": events[EVENT_LATE],
    }
