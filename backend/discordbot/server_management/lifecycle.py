from typing import Literal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from app.models import CustomUser
from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.server_management.hooks import enqueue_revocations_on_commit
from org.models import OrgLog
from telemetry.logging import get_logger

log = get_logger(__name__)

Slot = Literal["admin", "staff"]
SwitchReason = Literal["guild_switch", "reset"]

_SLOTS: tuple[Slot, ...] = ("admin", "staff")

_CATEGORY_TARGET_STATES = (
    DiscordManagedCategory.State.ACTIVE,
    DiscordManagedCategory.State.REMOVING,
)
_SWITCHED_CHANNEL_STATES = (
    DiscordManagedChannel.State.CREATING,
    DiscordManagedChannel.State.ACTIVE,
    DiscordManagedChannel.State.PENDING_DELETE,
)
_OPEN_REVOCATION_STATES = (
    DiscordRoleRevocation.State.PENDING,
    DiscordRoleRevocation.State.BLOCKED,
    DiscordRoleRevocation.State.BOT_MISSING,
)
_SWITCH_ACTIONS: dict[SwitchReason, str] = {
    "guild_switch": "discord_management_guild_switch",
    "reset": "discord_management_reset",
}


def _lock(management: DiscordServerManagement) -> DiscordServerManagement:
    return DiscordServerManagement.objects.select_for_update().get(pk=management.pk)


def _revoke(
    row: DiscordServerManagement, which: Slot, reason: str
) -> DiscordRoleRevocation | None:
    role_id: str | None = getattr(row, f"{which}_role_id")
    if not role_id or not row.guild_id:
        return None
    origin: str = (
        getattr(row, f"{which}_role_origin") or DiscordRoleRevocation.Origin.ADOPTED
    )
    category_ids = list(
        row.categories.filter(state__in=_CATEGORY_TARGET_STATES)
        .order_by("pk")
        .values_list("channel_id", flat=True)
    )
    revocation = DiscordRoleRevocation.objects.create(
        org_id=row.organization_id,
        guild_id=row.guild_id,
        role_id=role_id,
        origin=origin,
        category_ids=category_ids,
        delete_role=origin == DiscordRoleRevocation.Origin.CREATED,
        reason=reason,
    )
    log.info(
        "dsm_role_revocation_enqueued",
        system="discord",
        subsystem="server_management",
        org_id=row.organization_id,
        revocation_id=revocation.pk,
        which=which,
        reason=reason,
        delete_role=revocation.delete_role,
    )
    return revocation


def _move_channels_due(row: DiscordServerManagement) -> int:
    return DiscordManagedChannel.objects.filter(
        management=row, state__in=_SWITCHED_CHANNEL_STATES
    ).update(
        state=DiscordManagedChannel.State.PENDING_DELETE,
        delete_after=timezone.now(),
    )


def enqueue_role_revocation(
    management: DiscordServerManagement,
    which: Slot,
    reason: DiscordRoleRevocation.Reason,
) -> DiscordRoleRevocation | None:
    with transaction.atomic():
        revocation = _revoke(_lock(management), which, reason)
        if revocation is not None:
            enqueue_revocations_on_commit([revocation.pk])
        return revocation


def switch_management_guild(
    management: DiscordServerManagement,
    new_guild_id: str | None,
    *,
    reason: SwitchReason,
    actor: CustomUser | None,
) -> list[int]:
    with transaction.atomic():
        row = _lock(management)
        old_guild_id = row.guild_id
        revocation_reason = (
            DiscordRoleRevocation.Reason.RESET
            if reason == "reset"
            else DiscordRoleRevocation.Reason.GUILD_SWITCH
        )
        revocations = [
            revocation
            for which in _SLOTS
            if (revocation := _revoke(row, which, revocation_reason)) is not None
        ]
        channels_due = _move_channels_due(row)
        row.categories.all().delete()
        DiscordServerManagement.objects.filter(pk=row.pk).update(
            state=DiscordServerManagement.State.DISABLED,
            guild_id=new_guild_id,
            verified_at=None,
            verified_by=None,
            admin_role_id=None,
            staff_role_id=None,
            admin_role_origin=None,
            staff_role_origin=None,
            admin_role_missing=False,
            staff_role_missing=False,
            sync_generation=F("sync_generation") + 1,
            updated_by=actor,
            updated_at=timezone.now(),
        )
        revocation_ids = [revocation.pk for revocation in revocations]
        OrgLog.objects.create(
            organization_id=row.organization_id,
            actor=actor,
            action=_SWITCH_ACTIONS[reason],
            details={
                "old_guild_id": old_guild_id,
                "new_guild_id": new_guild_id,
                "revocation_ids": revocation_ids,
            },
        )
        enqueue_revocations_on_commit(revocation_ids)
    management.refresh_from_db()
    log.info(
        "dsm_guild_switched",
        system="discord",
        subsystem="server_management",
        org_id=management.organization_id,
        reason=reason,
        revocations=len(revocation_ids),
        channels_due=channels_due,
        rebound=new_guild_id is not None,
    )
    return revocation_ids


def switch_on_server_id_change(org_id: int, server_id: str | None) -> list[int]:
    management = (
        DiscordServerManagement.objects.filter(organization_id=org_id)
        .exclude(guild_id__isnull=True)
        .first()
    )
    if management is None or management.guild_id == (server_id or None):
        return []
    return switch_management_guild(management, None, reason="guild_switch", actor=None)


def revoke_for_org_deletion(org_id: int) -> list[int]:
    with transaction.atomic():
        row = (
            DiscordServerManagement.objects.select_for_update()
            .filter(organization_id=org_id)
            .first()
        )
        if row is None:
            return []
        revocations = [
            revocation
            for which in _SLOTS
            if (
                revocation := _revoke(
                    row, which, DiscordRoleRevocation.Reason.ORG_DELETED
                )
            )
            is not None
        ]
        channels_due = _move_channels_due(row)
        enqueue_revocations_on_commit(r.pk for r in revocations)
    log.info(
        "dsm_org_deletion_revoked",
        system="discord",
        subsystem="server_management",
        org_id=org_id,
        revocations=len(revocations),
        channels_due=channels_due,
    )
    return [revocation.pk for revocation in revocations]


def cancel_own_revocation(management: DiscordServerManagement, role_id: str) -> bool:
    with transaction.atomic():
        row = _lock(management)
        if not row.guild_id:
            return False
        deleted, _ = DiscordRoleRevocation.objects.filter(
            org_id=row.organization_id,
            guild_id=row.guild_id,
            role_id=role_id,
            state__in=_OPEN_REVOCATION_STATES,
        ).delete()
    if deleted:
        log.info(
            "dsm_role_revocation_cancelled",
            system="discord",
            subsystem="server_management",
            org_id=row.organization_id,
            count=deleted,
        )
    return bool(deleted)
