"""Org model signals.

- Blank an org's Discord server nicknames when its discord_server_id changes.
- Unbind Discord server management (revoking its roles in the old server)
  when a save moves discord_server_id away from the bound guild, and write
  role revocations before an org with server management is deleted.
- Enqueue a DF-role sync when an org's admins or staff change, or when a
  roster member's discordId or is_active changes or the account is deleted.
- Quarantine an account's imported promotion receipts before it is
  deleted, however the delete happens (instance, queryset, admin, API), so
  a receipt never stays linked to a vanished user and ticks a later owner
  of the same Discord ID.
- Release the promotion points an event's imported receipts hold before the
  event is deleted. The receipts outlive the event (``event`` becomes
  null), and a point holder must have an event, so they become
  ``not_applicable``; ledger entries keep their points with no event.
"""

from typing import Any

from django.conf import settings
from django.db.models.signals import (
    m2m_changed,
    post_init,
    post_save,
    pre_delete,
    pre_save,
)
from django.dispatch import receiver

from discordbot.server_management import lifecycle
from org import discord_management_hooks
from org.discord_names import reset_org_guild_nicknames
from org.models import Organization


@receiver(
    pre_save, sender="org.Organization", dispatch_uid="org_track_discord_server_id"
)
def track_org_discord_server_id(
    sender: type[Organization],
    instance: Organization,
    raw: bool = False,
    **kwargs: object,
) -> None:
    update_fields = kwargs.get("update_fields")
    if (
        raw
        or not instance.pk
        or (update_fields is not None and "discord_server_id" not in update_fields)
    ):
        instance._prior_discord_server_id = instance.discord_server_id
        return
    instance._prior_discord_server_id = (
        sender.objects.nocache()
        .filter(pk=instance.pk)
        .values_list("discord_server_id", flat=True)
        .first()
    )


@receiver(
    post_save, sender="org.Organization", dispatch_uid="org_reset_guild_nicknames"
)
def reset_guild_nicknames_on_server_change(
    sender: type[Organization],
    instance: Organization,
    created: bool = False,
    raw: bool = False,
    **kwargs: object,
) -> None:
    if raw or created:
        return
    prior = getattr(instance, "_prior_discord_server_id", instance.discord_server_id)
    current = instance.discord_server_id or None
    if (prior or None) == current:
        return
    reset_org_guild_nicknames(instance, enqueue=current is not None)


@receiver(
    post_save, sender="org.Organization", dispatch_uid="org_switch_discord_management"
)
def switch_discord_management_on_server_change(
    sender: type[Organization],
    instance: Organization,
    created: bool = False,
    raw: bool = False,
    **kwargs: object,
) -> None:
    update_fields = kwargs.get("update_fields")
    if (
        raw
        or created
        or (update_fields is not None and "discord_server_id" not in update_fields)
    ):
        return
    lifecycle.switch_on_server_id_change(instance.pk, instance.discord_server_id)


@receiver(
    pre_delete, sender="org.Organization", dispatch_uid="org_revoke_discord_management"
)
def revoke_discord_management_on_org_delete(
    sender: type[Organization], instance: Organization, **kwargs: object
) -> None:
    lifecycle.revoke_for_org_deletion(instance.pk)


_DSM_USER_FIELDS = ("discordId", "is_active")


def _roster_changed(
    instance: Organization | Any,
    action: str,
    reverse: bool,
    pk_set: set[int] | None,
    reverse_attr: str,
) -> None:
    if action == "pre_clear" and reverse:
        instance._dsm_cleared_org_ids = list(
            getattr(instance, reverse_attr).values_list("pk", flat=True)
        )
        return
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    if not reverse:
        org_ids = [instance.pk]
    elif action == "post_clear":
        org_ids = getattr(instance, "_dsm_cleared_org_ids", [])
    else:
        org_ids = list(pk_set or [])
    discord_management_hooks.enqueue_on_commit(org_ids, "roster_changed")


@receiver(
    m2m_changed,
    sender=Organization.admins.through,
    dispatch_uid="org_dsm_admins_changed",
)
def sync_discord_management_on_admins_change(
    sender: type,
    instance: Any,
    action: str,
    reverse: bool,
    pk_set: set[int] | None,
    **kwargs: object,
) -> None:
    _roster_changed(instance, action, reverse, pk_set, "admin_organizations")


@receiver(
    m2m_changed,
    sender=Organization.staff.through,
    dispatch_uid="org_dsm_staff_changed",
)
def sync_discord_management_on_staff_change(
    sender: type,
    instance: Any,
    action: str,
    reverse: bool,
    pk_set: set[int] | None,
    **kwargs: object,
) -> None:
    _roster_changed(instance, action, reverse, pk_set, "staff_organizations")


@receiver(post_init, sender=settings.AUTH_USER_MODEL, dispatch_uid="org_dsm_user_init")
def remember_discord_management_user_fields(
    sender: type, instance: Any, **kwargs: object
) -> None:
    deferred = instance.get_deferred_fields()
    instance._dsm_initial = {
        name: getattr(instance, name)
        for name in _DSM_USER_FIELDS
        if name not in deferred
    }


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="org_dsm_user_save")
def sync_discord_management_on_user_change(
    sender: type,
    instance: Any,
    created: bool = False,
    raw: bool = False,
    **kwargs: object,
) -> None:
    initial: dict[str, Any] = getattr(instance, "_dsm_initial", {})
    current = {
        name: getattr(instance, name)
        for name in _DSM_USER_FIELDS
        if name not in instance.get_deferred_fields()
    }
    instance._dsm_initial = current
    if raw or created:
        return
    if all(initial.get(name, value) == value for name, value in current.items()):
        return
    discord_management_hooks.enqueue_on_commit(
        discord_management_hooks.managed_org_ids_for_user(instance.pk),
        "user_changed",
    )


@receiver(
    pre_delete, sender=settings.AUTH_USER_MODEL, dispatch_uid="org_dsm_user_delete"
)
def sync_discord_management_on_user_delete(
    sender: type, instance: Any, **kwargs: object
) -> None:
    discord_management_hooks.enqueue_on_commit(
        discord_management_hooks.managed_org_ids_for_user(instance.pk),
        "user_deleted",
    )


@receiver(
    pre_delete, sender="app.CustomUser", dispatch_uid="org_promo_identity_deleted"
)
def cancel_promotion_identity_on_user_delete(
    sender: type, instance: Any, **kwargs: object
) -> None:
    # local: keep app and integration models out of signal-module import time
    from org.integration.lifecycle import cancel_or_redact_promotion_identity

    cancel_or_redact_promotion_identity(instance)


@receiver(pre_delete, sender="events.Event", dispatch_uid="org_promo_event_deleted")
def release_promotion_points_on_event_delete(
    sender: type, instance: Any, **kwargs: object
) -> None:
    # local: keep integration models out of signal-module import time
    from org.models_promotion_sync import (
        ExternalPromotionReceipt,
        PointReason,
        PointStatus,
    )

    ExternalPromotionReceipt.objects.filter(event_id=instance.pk).exclude(
        point_status=PointStatus.RETRACTED
    ).update(
        holds_point=False,
        point_status=PointStatus.NOT_APPLICABLE,
        point_reason=PointReason.NONE,
    )
