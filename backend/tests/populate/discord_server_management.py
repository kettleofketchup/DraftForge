"""Populate the server-management E2E organization (tests.data.discord_server_management)."""

from datetime import timedelta

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from social_django.models import UserSocialAuth

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from discordbot.models import (
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.server_management.constants import (
    DEFAULT_ADMIN_ALLOW,
    DEFAULT_STAFF_ALLOW,
)
from events.constants import DISCORD_SYNC_HORIZON, EventState
from events.models import Event, EventTeam
from league.models import League
from org.models import Organization, OrgLog
from tests.data.discord_server_management import (
    DSM_ADMIN,
    DSM_ADMIN_ROLE_ID,
    DSM_CATEGORY_ID,
    DSM_EVENT_NAME,
    DSM_EVENT_PK,
    DSM_EVENT_TEAM_NAMES,
    DSM_GUILD_ID,
    DSM_LEAGUE,
    DSM_LEAGUE_STAFF,
    DSM_MEMBER,
    DSM_ORG,
    DSM_OWNER,
    DSM_PLAYERS,
    DSM_STAFF,
    DSM_STAFF_ROLE_ID,
    DSM_TOURNAMENT,
    DSM_USERS,
    DSM_VOICE_IDS,
)
from tests.populate.utils import ensure_org_user
from tournament.models import Team, Tournament
from user.models import PositionsModel


def _set_roster(org: Organization, field: str, user: CustomUser) -> None:
    through = getattr(Organization, field).through
    through.objects.filter(organization_id=org.pk).exclude(
        customuser_id=user.pk
    ).delete()
    through.objects.get_or_create(organization_id=org.pk, customuser_id=user.pk)


@transaction.atomic
def populate_discord_server_management_data(
    force: bool = False, enabled: bool = True
) -> None:
    """Use through tables so fixture population does not enqueue role sync."""
    users: dict[int, CustomUser] = {}
    for data in DSM_USERS:
        user = CustomUser.objects.filter(pk=data.pk).first()
        if user is None:
            user = CustomUser(pk=data.pk, positions=PositionsModel.objects.create())
            user.set_unusable_password()
        user.username, user.nickname, user.discordId = (
            data.username,
            data.nickname,
            data.discord_id,
        )
        user.is_staff, user.is_superuser = data.is_staff, data.is_superuser
        user.save()
        UserSocialAuth.objects.update_or_create(
            provider="discord", uid=data.discord_id, defaults={"user": user}
        )
        users[data.pk] = user
    org, _ = Organization.objects.update_or_create(
        pk=DSM_ORG.pk,
        defaults={
            "name": DSM_ORG.name,
            "owner": users[DSM_OWNER.pk],
            "timezone": DSM_ORG.timezone,
        },
    )
    QuerySet.update(
        Organization.objects.filter(pk=org.pk), discord_server_id=DSM_GUILD_ID
    )
    _set_roster(org, "admins", users[DSM_ADMIN.pk])
    _set_roster(org, "staff", users[DSM_STAFF.pk])
    for data in (DSM_OWNER, DSM_ADMIN, DSM_STAFF, DSM_MEMBER, *DSM_PLAYERS):
        ensure_org_user(users[data.pk], org)
    league, _ = League.objects.update_or_create(
        pk=DSM_LEAGUE.pk,
        defaults={
            "name": DSM_LEAGUE.name,
            "steam_league_id": DSM_LEAGUE.steam_league_id,
            "organization": org,
        },
    )
    league.staff.set([users[DSM_LEAGUE_STAFF.pk]])
    tournament, _ = Tournament.objects.update_or_create(
        pk=DSM_TOURNAMENT.pk,
        defaults={
            "name": DSM_TOURNAMENT.name,
            "league": league,
            "state": DSM_TOURNAMENT.state,
            "date_played": timezone.now(),
        },
    )
    for data in DSM_TOURNAMENT.teams:
        team, _ = Team.objects.update_or_create(
            tournament=tournament,
            name=data.name,
            defaults={"captain": users[data.captain.pk]},
        )
        team.members.set([users[u.pk] for u in data.members])
    tournament.users.set([users[u.pk] for u in DSM_PLAYERS])
    start = timezone.now() + DISCORD_SYNC_HORIZON + timedelta(days=14)
    event, _ = Event.objects.update_or_create(
        pk=DSM_EVENT_PK,
        defaults={
            "name": DSM_EVENT_NAME,
            "organization": org,
            "scheduled_at": start,
            "ends_at": start + timedelta(hours=3),
            "state": EventState.SIGNUPS_OPEN,
            "created_by": users[DSM_ADMIN.pk],
        },
    )
    for i, name in enumerate(DSM_EVENT_TEAM_NAMES):
        members = DSM_PLAYERS[i * 5 : (i + 1) * 5]
        team, _ = EventTeam.objects.update_or_create(
            event=event, name=name, defaults={"captain": users[members[0].pk]}
        )
        team.members.set([users[u.pk] for u in members])
    if force:
        DiscordManagedChannel.objects.filter(guild_id=DSM_GUILD_ID).delete()
        DiscordRoleRevocation.objects.filter(guild_id=DSM_GUILD_ID).delete()
        OrgLog.objects.filter(organization=org, action__startswith="discord_").delete()
    row, _ = DiscordServerManagement.objects.update_or_create(
        organization=org,
        defaults={
            "state": "enabled" if enabled else "disabled",
            "guild_id": DSM_GUILD_ID,
            "verified_at": timezone.now(),
            "verified_by": users[DSM_ADMIN.pk],
            "admin_role_id": DSM_ADMIN_ROLE_ID,
            "staff_role_id": DSM_STAFF_ROLE_ID,
            "admin_role_name": "DF Admin",
            "staff_role_name": "DF Staff",
            "admin_role_origin": "adopted",
            "staff_role_origin": "adopted",
            "admin_permissions": str(DEFAULT_ADMIN_ALLOW),
            "staff_permissions": str(DEFAULT_STAFF_ALLOW),
            "admin_role_missing": False,
            "staff_role_missing": False,
            "sync_state": "idle",
            "last_sync_summary": {},
            "last_sync_finished_at": None,
        },
    )
    if force:
        row.categories.all().delete()
    DiscordManagedCategory.objects.update_or_create(
        management=row,
        channel_id=DSM_CATEGORY_ID,
        defaults={
            "guild_id": DSM_GUILD_ID,
            "name": "Tournament Category",
            "origin": "adopted",
            "state": "active",
            "lobby_channel_id": DSM_VOICE_IDS[0],
        },
    )
    for obj in (org, league, tournament, event):
        invalidate_obj(obj)
