"""Populate the Steam ID and proof E2E data (tests.data.proof_requirements).

populate_proof_requirements_data creates org 98, its owner, three members,
an event that requires validated rank proof (with one held signup) and an
event that requires a Steam ID for Steam games. It only touches this
feature's rows. proof_requirements_test_data is the lookup the spec reads.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState, SignupStatus
from events.eligibility.store import recheck_signup
from events.models import Event, EventSignup
from org.models import Organization, OrgUser
from org.models_profiles import PlayerDotaProfile
from tests.data.models import TestUser
from tests.data.proof_requirements import (
    EVENT_PROOF,
    EVENT_STEAM,
    PROOF_HELD,
    PROOF_HELD_STEAM_ACCOUNT_ID,
    PROOF_HOST,
    PROOF_NO_STEAM,
    PROOF_ORG,
    PROOF_RANK_SCREENSHOT,
    PROOF_USERS,
    PROOF_VIEWER,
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
    user.steam_account_id = None
    user.steamid = None
    user.save()
    return user


def _ensure_org(host: CustomUser) -> Organization:
    org, _ = Organization.objects.update_or_create(
        pk=PROOF_ORG.pk,
        defaults={
            "name": PROOF_ORG.name,
            "description": PROOF_ORG.description,
            "logo": "",
            "timezone": PROOF_ORG.timezone,
            "owner": host,
        },
    )
    org.admins.add(host)
    invalidate_obj(org)
    return org


def _held_profile(org_user: OrgUser) -> None:
    PlayerDotaProfile.objects.filter(org_user=org_user).delete()
    profile = PlayerDotaProfile(
        org_user=org_user,
        rank_medal="Legend",
        rank_screenshot=PROOF_RANK_SCREENSHOT,
        pos_1=True,
    )
    profile.declare_rank("previous")
    profile.save()


def _event(org: Organization, host: CustomUser, name: str, **fields: Any) -> Event:
    start = timezone.now() + timedelta(days=7)
    return Event.objects.create(
        organization=org,
        name=name,
        tournament_name=name,
        description="Steam ID and proof E2E scenario.",
        scheduled_at=start,
        ends_at=start + timedelta(hours=3),
        state=EventState.SIGNUPS_OPEN,
        allow_user_signups=True,
        auto_approve=True,
        game_type=GameType.DOTA2,
        discord_announcement=False,
        discord_mark_interested=False,
        created_by=host,
        host=host,
        **fields,
    )


@transaction.atomic
def populate_proof_requirements_data(force: bool = False) -> None:
    """Reset the users and profiles; `force` also rebuilds the events."""
    print("  Populating Steam ID and proof E2E data...")
    users = {data.pk: _ensure_user(data) for data in PROOF_USERS}
    host = users[PROOF_HOST.pk]
    held = users[PROOF_HELD.pk]
    held.steam_account_id = PROOF_HELD_STEAM_ACCOUNT_ID
    held.save(update_fields=["steam_account_id", "steamid"])
    org = _ensure_org(host)
    org_users = {pk: ensure_org_user(user, org) for pk, user in users.items()}
    _held_profile(org_users[PROOF_HELD.pk])

    events = Event.objects.nocache().filter(
        organization=org, name__in=(EVENT_PROOF, EVENT_STEAM)
    )
    if force or events.count() != 2:
        delete_events(events)
        proof = _event(
            org,
            host,
            EVENT_PROOF,
            require_validated_proof=True,
            discord_require_rank_screenshot=True,
        )
        _event(org, host, EVENT_STEAM, require_steam_id_for_steam_games=True)
        signup = EventSignup.objects.create(
            event=proof, user=held, status=SignupStatus.PENDING_APPROVAL
        )
        recheck_signup(signup)
    for model in (Event, EventSignup, OrgUser, PlayerDotaProfile, CustomUser):
        invalidate_model(model)


def proof_requirements_test_data() -> dict[str, Any]:
    """PKs the spec looks up (never hardcoded there)."""
    events = dict(
        Event.objects.nocache()
        .filter(organization_id=PROOF_ORG.pk)
        .values_list("name", "pk")
    )
    proof_pk = events[EVENT_PROOF]
    signup_pk = (
        EventSignup.objects.nocache()
        .filter(event_id=proof_pk, user_id=PROOF_HELD.pk)
        .values_list("pk", flat=True)
        .get()
    )
    return {
        "org_pk": PROOF_ORG.pk,
        "host_pk": PROOF_HOST.pk,
        "held_pk": PROOF_HELD.pk,
        "no_steam_pk": PROOF_NO_STEAM.pk,
        "viewer_pk": PROOF_VIEWER.pk,
        "proof_event_pk": proof_pk,
        "steam_event_pk": events[EVENT_STEAM],
        "held_signup_pk": signup_pk,
    }
