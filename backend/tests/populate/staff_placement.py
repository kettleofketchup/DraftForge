"""Populate the staff placement override E2E data (tests.data.staff_placement).

Builds org 97, its users, a members-only event that requires a Steam ID and a
gated-rosters event (#524). The spec's reset endpoint rebuilds them with
force=True and resets the org's staff override policy.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.cache_utils import invalidate_model, invalidate_obj
from app.models import CustomUser, GameType
from events.constants import (
    Commitment,
    EventState,
    MaybePlacement,
    MembershipRequirement,
    MultiRosterFit,
)
from events.models import Event, EventRoster, EventSignup
from events.rosters.schemas import RosterTemplate
from events.signups.admission import admit_signup
from events.signups.ledger import SignupActor
from org.models import Organization, OrgUser, PlayerDotaProfile
from org.settings_constants import StaffOverridePolicy, default_warning_codes
from org.settings_service import update_org_settings
from tests.data.models import TestUser
from tests.data.staff_placement import (
    STAFF_PLACEMENT_AWAITING_SORT,
    STAFF_PLACEMENT_BAND_COUNT,
    STAFF_PLACEMENT_BAND_SIZE,
    STAFF_PLACEMENT_EVENT,
    STAFF_PLACEMENT_FILL_MAYBE,
    STAFF_PLACEMENT_GATED_EVENT,
    STAFF_PLACEMENT_GATED_USERS,
    STAFF_PLACEMENT_HOST,
    STAFF_PLACEMENT_LOWER_KEY,
    STAFF_PLACEMENT_LOWER_SEATED,
    STAFF_PLACEMENT_MEMBER,
    STAFF_PLACEMENT_ORG,
    STAFF_PLACEMENT_OUT_OF_RANGE,
    STAFF_PLACEMENT_OUTSIDER,
    STAFF_PLACEMENT_UPPER_KEY,
    STAFF_PLACEMENT_UPPER_SEATED,
    STAFF_PLACEMENT_USERS,
)
from tests.populate.utils import delete_events, ensure_org_user
from user.models import PositionsModel


def _ensure_user(data: TestUser) -> CustomUser:
    user = CustomUser.objects.filter(pk=data.pk).first()
    if user is not None and user.username != data.username:
        raise RuntimeError(
            f"Staff placement user pk {data.pk} is taken by {user.username!r}."
        )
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


def _ensure_reported_mmr(user: CustomUser, org: Organization, mmr: int | None) -> None:
    org_user = ensure_org_user(user, org)
    PlayerDotaProfile.objects.update_or_create(org_user=org_user, defaults={"mmr": mmr})


def _mmr_gate(*, min: int | None = None, max: int | None = None) -> dict[str, Any]:
    return {
        "metric": "dota_mmr_reported",
        "min": min,
        "max": max,
        "band_size": STAFF_PLACEMENT_BAND_SIZE,
        "band_count": STAFF_PLACEMENT_BAND_COUNT,
        "on_missing": "out_of_range",
    }


def _gated_template() -> dict[str, Any]:
    raw = {
        "rosters": [
            {
                "key": STAFF_PLACEMENT_UPPER_KEY,
                "name": "Upper",
                "capacity": 2,
                "gates": [_mmr_gate(min=3000, max=3400)],
                "special_seats": [],
            },
            {
                "key": STAFF_PLACEMENT_LOWER_KEY,
                "name": "Lower",
                "capacity": 2,
                "gates": [_mmr_gate(max=3200)],
                "special_seats": [],
            },
        ]
    }
    return RosterTemplate.model_validate(raw).model_dump(mode="json")


def _event_fields(org: Organization, host: CustomUser, name: str) -> dict[str, Any]:
    start = timezone.now() + timedelta(days=7)
    return {
        "organization": org,
        "name": name,
        "tournament_name": name,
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


def _create_gated_event(
    org: Organization, host: CustomUser, users: dict[int, CustomUser]
) -> None:
    fields = _event_fields(org, host, STAFF_PLACEMENT_GATED_EVENT)
    fields.update(
        require_steam_id=False,
        roster_template=_gated_template(),
        multi_roster_fit=MultiRosterFit.AWAITING_SORT,
        maybe_placement=MaybePlacement.FILL_LIST,
    )
    event = Event.objects.create(**fields)
    actor = SignupActor.system()
    main = (
        *STAFF_PLACEMENT_UPPER_SEATED,
        *STAFF_PLACEMENT_LOWER_SEATED,
        STAFF_PLACEMENT_AWAITING_SORT,
        STAFF_PLACEMENT_OUT_OF_RANGE,
    )
    for data in main:
        admit_signup(event, users[data.pk], intent=Commitment.MAIN, actor=actor)
    admit_signup(
        event,
        users[STAFF_PLACEMENT_FILL_MAYBE.pk],
        intent=Commitment.MAYBE,
        actor=actor,
    )


def reset_staff_override_policy(policy: str = StaffOverridePolicy.SILENT) -> None:
    """Set org 97's policy and restore every warning code; ValueError on a bad policy."""
    org = Organization.objects.get(pk=STAFF_PLACEMENT_ORG.pk)
    update_org_settings(
        org,
        actor=None,
        changes={
            "staff_override_policy": policy,
            "staff_override_warning_codes": default_warning_codes(),
        },
    )


@transaction.atomic
def populate_staff_placement_data(force: bool = False) -> None:
    """Create org 97, its users and both open events.

    Users and memberships are reset in place. `force` rebuilds the events and
    their signups.
    """
    print("  Populating staff placement override E2E data...")
    users = {
        data.pk: _ensure_user(data)
        for data in (*STAFF_PLACEMENT_USERS, *STAFF_PLACEMENT_GATED_USERS)
    }
    host = users[STAFF_PLACEMENT_HOST.pk]
    org = _ensure_org(host)
    OrgUser.objects.filter(
        organization=org, user_id=STAFF_PLACEMENT_OUTSIDER.pk
    ).delete()
    ensure_org_user(host, org)
    ensure_org_user(users[STAFF_PLACEMENT_MEMBER.pk], org)
    for data in STAFF_PLACEMENT_GATED_USERS:
        _ensure_reported_mmr(users[data.pk], org, data.mmr)
    events = Event.objects.nocache().filter(organization=org)
    if not force and sorted(events.values_list("name", flat=True)) == sorted(
        (STAFF_PLACEMENT_EVENT, STAFF_PLACEMENT_GATED_EVENT)
    ):
        return
    delete_events(events)
    Event.objects.create(**_event_fields(org, host, STAFF_PLACEMENT_EVENT))
    _create_gated_event(org, host, users)
    for model in (Event, EventRoster, EventSignup, OrgUser, PlayerDotaProfile):
        invalidate_model(model)


def staff_placement_test_data() -> dict[str, Any]:
    """PKs the spec reads (never hardcoded there)."""
    event_pk = (
        Event.objects.nocache()
        .filter(organization_id=STAFF_PLACEMENT_ORG.pk, name=STAFF_PLACEMENT_EVENT)
        .values_list("pk", flat=True)
        .get()
    )
    gated_event_pk = (
        Event.objects.nocache()
        .filter(
            organization_id=STAFF_PLACEMENT_ORG.pk, name=STAFF_PLACEMENT_GATED_EVENT
        )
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
        "gated_event_pk": gated_event_pk,
        "gated_event_name": STAFF_PLACEMENT_GATED_EVENT,
        "upper_roster_key": STAFF_PLACEMENT_UPPER_KEY,
        "lower_roster_key": STAFF_PLACEMENT_LOWER_KEY,
        "upper_seated_pks": [u.pk for u in STAFF_PLACEMENT_UPPER_SEATED],
        "lower_seated_pks": [u.pk for u in STAFF_PLACEMENT_LOWER_SEATED],
        "awaiting_sort_pk": STAFF_PLACEMENT_AWAITING_SORT.pk,
        "awaiting_sort_username": STAFF_PLACEMENT_AWAITING_SORT.username,
        "out_of_range_pk": STAFF_PLACEMENT_OUT_OF_RANGE.pk,
        "out_of_range_username": STAFF_PLACEMENT_OUT_OF_RANGE.username,
        "fill_maybe_pk": STAFF_PLACEMENT_FILL_MAYBE.pk,
        "fill_maybe_username": STAFF_PLACEMENT_FILL_MAYBE.username,
    }
