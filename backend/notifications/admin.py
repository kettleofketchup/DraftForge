from django.contrib import admin
from django.forms import ModelForm
from django.http import HttpRequest

from notifications.models import (
    MessageDelivery,
    NotificationPreference,
    OrgNotificationPolicy,
)


@admin.register(OrgNotificationPolicy)
class OrgNotificationPolicyAdmin(admin.ModelAdmin):
    list_display = [
        "organization",
        "granularity",
        "dm_fallback_ephemeral",
        "updated_at",
    ]
    list_filter = ["granularity", "dm_fallback_ephemeral"]
    raw_id_fields = ["organization", "updated_by"]
    readonly_fields = ["known_groups", "known_keys", "created_at", "updated_at"]
    search_fields = ["organization__name"]

    def save_model(
        self,
        request: HttpRequest,
        obj: OrgNotificationPolicy,
        form: ModelForm,
        change: bool,
    ) -> None:
        obj.adopt_registry(
            groups="opt_out_groups" in form.changed_data,
            keys="essential_keys" in form.changed_data,
        )
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ["user", "organization", "scope", "opted_out", "updated_at"]
    list_filter = ["opted_out"]
    raw_id_fields = ["user", "organization"]
    search_fields = ["scope", "user__username"]


@admin.register(MessageDelivery)
class MessageDeliveryAdmin(admin.ModelAdmin):
    list_display = [
        "message_key",
        "status",
        "channel",
        "recipient_ref",
        "event_ref",
        "error_code",
        "created_at",
    ]
    list_filter = ["status", "channel", "essential", "group_key"]
    raw_id_fields = ["recipient", "organization", "event", "tournament", "dm"]
    search_fields = ["message_key", "dedupe_key", "discord_user_id"]
    readonly_fields = [
        f"{name}_ref" for name in ("recipient", "organization", "event", "tournament")
    ]
