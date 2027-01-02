from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from common.game import GameType
from events.constants import EventState
from events.models import Event
from league.models import League
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import MmrChangeRequest, Organization, OrgUser
from org.standing.registry import tracks
from tests.data.org_navigation import (
    EVENT_NAMES,
    LEAGUE_NAMES,
    ORG_NAME,
    ROLE_USERNAMES,
)
from tests.populate.utils import ensure_org_user
from user.models import PositionsModel, ProfileClaimRequest


def populate_org_navigation_data(force: bool = False) -> None:
    reset_org_navigation_data()


@transaction.atomic
def reset_org_navigation_data() -> dict[str, Any]:
    users: dict[str, CustomUser] = {}
    for role, username in ROLE_USERNAMES.items():
        user, created = CustomUser.objects.get_or_create(username=username)
        if created:
            user.positions = PositionsModel.objects.create()
            user.set_unusable_password()
        user.nickname = f"Navigation {role.title()}"
        user.is_staff = False
        user.is_superuser = False
        user.discordId = str(980_000_000_000_000_000 + user.pk)
        user.save()
        users[role] = user
    org, _ = Organization.objects.update_or_create(
        name=ORG_NAME,
        defaults={
            "owner": users["admin"],
            "members_private": True,
            "description": "Synthetic organization for section navigation tests.",
            "timezone": "UTC",
            "logo": "",
            "discord_server_id": None,
        },
    )
    org.admins.set([users["admin"]])
    org.staff.clear()
    org.promoters.clear()
    OrgUser.objects.filter(organization=org).exclude(
        user__in=[users["admin"], users["member"]]
    ).delete()
    for role in ("admin", "member"):
        ensure_org_user(users[role], org, mmr=4200)
    for index, name in enumerate(LEAGUE_NAMES):
        League.objects.update_or_create(
            organization=org,
            name=name,
            defaults={"timezone": "UTC", "steam_league_id": 18980 + index},
        )
    for index, name in enumerate(EVENT_NAMES):
        Event.objects.update_or_create(
            organization=org,
            name=name,
            defaults={
                "scheduled_at": timezone.now() + timedelta(days=index + 1),
                "state": EventState.UPCOMING,
                "created_by": users["admin"],
            },
        )
    for feature in (
        FeatureKey.CONTRIBUTIONS,
        FeatureKey.CONDUCT,
        FeatureKey.LEADERSHIP,
        FeatureKey.PROMOTION,
    ):
        set_org_feature(org, feature, enabled=True, actor=users["admin"])
    ProfileClaimRequest.objects.filter(organization=org).delete()
    ProfileClaimRequest.objects.create(
        organization=org,
        claimer=users["admin"],
        target_user=users["member"],
    )
    MmrChangeRequest.objects.filter(organization=org).delete()
    MmrChangeRequest.objects.create(
        organization=org,
        requester=users["member"],
        subject_user=users["member"],
        org_user=OrgUser.objects.get(organization=org, user=users["member"]),
        target=MmrChangeRequest.Target.ORG,
        game_type=GameType.DOTA2,
        requested_mmr=4300,
        previous_mmr=4200,
        screenshot="mmr_requests/navigation-test.png",
        screenshot_content_type="image/png",
    )
    invalidate_obj(org)
    for user in users.values():
        invalidate_obj(user)
    return org_navigation_test_data()


def org_navigation_test_data() -> dict[str, Any]:
    org = Organization.objects.get(name=ORG_NAME)
    return {
        "org": {"pk": org.pk, "name": org.name},
        "users": {
            role: {"pk": user.pk, "username": user.username}
            for role, username in ROLE_USERNAMES.items()
            for user in [CustomUser.objects.get(username=username)]
        },
        "counts": {
            "leagues": League.objects.filter(organization=org).count(),
            "events": Event.objects.filter(organization=org).count(),
            "users": OrgUser.objects.filter(organization=org).count(),
            "claims_pending": ProfileClaimRequest.objects.filter(
                organization=org, status="pending"
            ).count(),
            "mmr_pending": MmrChangeRequest.objects.filter(
                organization=org, status="pending"
            ).count(),
        },
        "tracks": [{"value": t.key, "label": t.label} for t in tracks()],
    }
