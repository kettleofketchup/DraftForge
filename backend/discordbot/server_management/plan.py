from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.server_management.internal_schemas import (
    OrgList,
    PlanCategory,
    RevocationPlan,
    SyncPlan,
)
from org.models import Organization

State = DiscordServerManagement.State

PLAN_CATEGORY_STATES = (
    DiscordManagedCategory.State.ACTIVE,
    DiscordManagedCategory.State.REMOVING,
)
OPEN_REVOCATION_STATES = (
    DiscordRoleRevocation.State.PENDING,
    DiscordRoleRevocation.State.BLOCKED,
)
_RECORDED_CHANNEL_STATES = (
    DiscordManagedChannel.State.CREATING,
    DiscordManagedChannel.State.ACTIVE,
    DiscordManagedChannel.State.PENDING_DELETE,
)


def management_for(org_id: int) -> DiscordServerManagement | None:
    return DiscordServerManagement.objects.filter(organization_id=org_id).first()


def org_server_id(org_id: int) -> str | None:
    return (
        Organization.objects.nocache()
        .filter(pk=org_id)
        .values_list("discord_server_id", flat=True)
        .first()
    )


def is_syncable(row: DiscordServerManagement, server_id: str | None) -> bool:
    if row.state == State.REVOKING:
        return bool(row.guild_id)
    return row.state == State.ENABLED and row.is_verified_fresh(server_id)


def syncable_org_list() -> OrgList:
    rows = DiscordServerManagement.objects.filter(
        state__in=(State.ENABLED, State.REVOKING)
    ).order_by("organization_id")
    server_ids = dict(
        Organization.objects.nocache()
        .filter(pk__in=[r.organization_id for r in rows])
        .values_list("pk", "discord_server_id")
    )
    org_ids = [
        r.organization_id
        for r in rows
        if is_syncable(r, server_ids.get(r.organization_id))
    ]
    revocation_ids = list(
        DiscordRoleRevocation.objects.filter(state__in=OPEN_REVOCATION_STATES)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    return OrgList(org_ids=org_ids, revocation_ids=revocation_ids)


def _roster(org_id: int) -> tuple[set[int], set[int]]:
    org = (
        Organization.objects.nocache()
        .filter(pk=org_id)
        .values_list("owner_id", flat=True)
        .first()
    )
    admin_pks = set(
        Organization.admins.through.objects.filter(organization_id=org_id).values_list(
            "customuser_id", flat=True
        )
    )
    if org is not None:
        admin_pks.add(org)
    staff_pks = set(
        Organization.staff.through.objects.filter(organization_id=org_id).values_list(
            "customuser_id", flat=True
        )
    )
    return admin_pks, staff_pks - admin_pks


def _resolve_discord_ids(
    pks: set[int],
) -> tuple[dict[int, str], list[int], list[int]]:
    users = list(
        CustomUser.objects.nocache()
        .filter(pk__in=pks, is_active=True)
        .values_list("pk", "discordId")
    )
    linked = {pk: str(did) for pk, did in users if did}
    unlinked = sorted(pk for pk, did in users if not did)
    proven = set(
        UserSocialAuth.objects.filter(
            provider="discord", user_id__in=linked, uid__in=linked.values()
        ).values_list("user_id", "uid")
    )
    verified = {pk: did for pk, did in linked.items() if (pk, did) in proven}
    unverified = sorted(pk for pk in linked if pk not in verified)
    return verified, unlinked, unverified


def roster_preview(org_id: int) -> tuple[int, int, int]:
    admin_pks, staff_pks = _roster(org_id)
    verified, unlinked, unverified = _resolve_discord_ids(admin_pks | staff_pks)
    return len(verified), len(unlinked), len(unverified)


def build_sync_plan(org_id: int) -> SyncPlan:
    row = management_for(org_id)
    if row is None or not is_syncable(row, org_server_id(org_id)):
        return SyncPlan(available=False)
    categories = [
        PlanCategory(
            channel_id=c.channel_id,
            state=c.state,
            authorized_mask=int(c.authorized_mask),
            excluded_channel_ids=[str(x) for x in c.excluded_channel_ids or []],
            lobby_channel_id=c.lobby_channel_id,
        )
        for c in row.categories.filter(state__in=PLAN_CATEGORY_STATES).order_by("pk")
    ]
    managed_channels = list(
        DiscordManagedChannel.objects.filter(
            management=row,
            guild_id=row.guild_id,
            state__in=_RECORDED_CHANNEL_STATES,
            channel_id__isnull=False,
        )
        .order_by("pk")
        .values_list("channel_id", flat=True)
    )
    desired_admin: list[str] = []
    desired_staff: list[str] = []
    unlinked: list[int] = []
    unverified: list[int] = []
    if row.state == State.ENABLED:
        admin_pks, staff_pks = _roster(org_id)
        verified, unlinked, unverified = _resolve_discord_ids(admin_pks | staff_pks)
        desired_admin = sorted({verified[pk] for pk in admin_pks if pk in verified})
        desired_staff = sorted(
            {verified[pk] for pk in staff_pks if pk in verified} - set(desired_admin)
        )
    return SyncPlan(
        available=True,
        generation=row.sync_generation,
        state=row.state,
        guild_id=row.guild_id,
        admin_role_id=row.admin_role_id,
        staff_role_id=row.staff_role_id,
        admin_role_origin=row.admin_role_origin,
        staff_role_origin=row.staff_role_origin,
        admin_allow=row.admin_allow(),
        staff_allow=row.staff_allow(),
        desired_admin=desired_admin,
        desired_staff=desired_staff,
        skipped_unlinked=unlinked,
        skipped_unverified_link=unverified,
        categories=categories,
        managed_channels=managed_channels,
    )


def build_revocation_plan(revocation_id: int) -> RevocationPlan:
    row = DiscordRoleRevocation.objects.filter(
        pk=revocation_id, state__in=OPEN_REVOCATION_STATES
    ).first()
    if row is None:
        return RevocationPlan(available=False)
    return RevocationPlan(
        available=True,
        revocation_id=row.pk,
        org_id=row.org_id,
        guild_id=row.guild_id,
        role_id=row.role_id,
        origin=row.origin,
        category_ids=[str(c) for c in row.category_ids or []],
        delete_role=row.delete_role,
        reason=row.reason,
    )
