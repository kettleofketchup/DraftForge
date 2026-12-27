from collections.abc import Sequence
from typing import Any

from django.contrib import admin
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.text import capfirst

from org.accounts import clear_mmr_verifier, lock_account_memberships
from org.api_connections.lifecycle import handle_credential_owner_loss
from org.promotion.services import release_earning_sends
from org.standing import api as standing
from seasons import hooks as season_hooks
from surveys import hooks as survey_hooks

from .models import CustomUser


class CustomUserAdmin(admin.ModelAdmin):
    list_display = ["username", "steamid", "is_superuser", "is_staff"]
    readonly_fields = [
        "discordNickname",
        "steam_account_verified_at",
        "steam_account_verified_by",
        "steam_account_verified_org",
        "steam_account_exists_checked_at",
        "steam_account_not_found_at",
        "steam_account_lookup_failed_at",
    ]
    exclude = ["guildNickname"]

    def get_deleted_objects(
        self, objs: Sequence[CustomUser] | QuerySet[CustomUser], request: HttpRequest
    ) -> tuple[list[Any], dict[str, int], set[str], list[str]]:
        to_delete, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        user_pks = [obj.pk for obj in objs]
        blocker_sets = [
            *((qs, True) for qs in standing.deletion_blockers(user_pks)),
            *((qs, False) for qs in season_hooks.deletion_blockers(user_pks)),
        ]
        for blockers, deletes_rows in blocker_sets:
            opts = blockers.model._meta
            prefix = f"{capfirst(opts.verbose_name)}: "
            protected = [item for item in protected if not str(item).startswith(prefix)]
            entries = list(blockers)
            if entries:
                to_delete = [*to_delete, *(f"{prefix}{entry}" for entry in entries)]
                name = str(opts.verbose_name_plural)
                model_count = {
                    **model_count,
                    name: model_count.get(name, 0) + len(entries),
                }
                if not deletes_rows:
                    perms_needed = perms_needed - {opts.verbose_name}
                elif not request.user.has_perm(
                    f"{opts.app_label}.delete_{opts.model_name}"
                ):
                    perms_needed = {*perms_needed, opts.verbose_name}
        return to_delete, model_count, perms_needed, protected

    def delete_model(self, request: HttpRequest, obj: CustomUser) -> None:
        with transaction.atomic():
            lock_account_memberships([obj])
            handle_credential_owner_loss(obj)
            release_earning_sends(obj)
            standing.on_user_deleted(obj, actor=request.user)
            clear_mmr_verifier(obj)
            survey_hooks.identity_forgotten(obj.pk)
            season_hooks.identity_forgotten(obj.pk)
            super().delete_model(request, obj)

    def delete_queryset(
        self, request: HttpRequest, queryset: QuerySet[CustomUser]
    ) -> None:
        with transaction.atomic():
            lock_account_memberships(list(queryset))
            for user in queryset:
                handle_credential_owner_loss(user)
                release_earning_sends(user)
                standing.on_user_deleted(user, actor=request.user)
                clear_mmr_verifier(user)
                survey_hooks.identity_forgotten(user.pk)
                season_hooks.identity_forgotten(user.pk)
            super().delete_queryset(request, queryset)


admin.site.register(CustomUser, CustomUserAdmin)
