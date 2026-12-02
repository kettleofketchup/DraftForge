from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db.models.signals import m2m_changed, post_save, pre_delete, pre_save
from django.dispatch import receiver

from discordbot.server_management import hooks as discord_management_hooks
from discordbot.server_management import lifecycle

if TYPE_CHECKING:
    from org.models import Organization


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
    sender="org.Organization_admins",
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
    sender="org.Organization_staff",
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


@receiver(
    pre_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="dsm_user_before_save"
)
def remember_discord_management_user_fields(
    sender: type,
    instance: Any,
    raw: bool = False,
    update_fields: frozenset[str] | None = None,
    **kwargs: object,
) -> None:
    instance._dsm_user_changed = False
    if raw or instance._state.adding:
        return
    fields = set(_DSM_USER_FIELDS) - instance.get_deferred_fields()
    if update_fields is not None:
        fields &= update_fields
    if not fields:
        return
    previous = sender.objects.nocache().filter(pk=instance.pk).values(*fields).first()
    instance._dsm_user_changed = previous is not None and any(
        previous[name] != getattr(instance, name) for name in fields
    )


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="org_dsm_user_save")
def sync_discord_management_on_user_change(
    sender: type,
    instance: Any,
    created: bool = False,
    raw: bool = False,
    **kwargs: object,
) -> None:
    if raw or created or not getattr(instance, "_dsm_user_changed", False):
        return
    instance._dsm_user_changed = False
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


@receiver(pre_save, sender="org.Organization", dispatch_uid="dsm_owner_before_save")
def remember_owner(
    sender: type,
    instance: Organization,
    raw: bool = False,
    update_fields: frozenset[str] | None = None,
    **kwargs: object,
) -> None:
    instance._dsm_owner_changed = False
    if raw or instance._state.adding or "owner_id" in instance.get_deferred_fields():
        return
    if update_fields is not None and {"owner", "owner_id"}.isdisjoint(update_fields):
        return
    previous = (
        sender.objects.nocache()
        .filter(pk=instance.pk)
        .values_list("owner_id", flat=True)
        .first()
    )
    instance._dsm_owner_changed = previous != instance.owner_id


@receiver(post_save, sender="org.Organization", dispatch_uid="dsm_owner_save")
def sync_owner_change(
    sender: type,
    instance: Organization,
    created: bool = False,
    raw: bool = False,
    **kwargs: object,
) -> None:
    if not raw and not created and getattr(instance, "_dsm_owner_changed", False):
        instance._dsm_owner_changed = False
        discord_management_hooks.enqueue_on_commit(
            [instance.pk], "ownership_transferred"
        )
