from django.contrib import admin
from django.db.models import Model
from django.http import HttpRequest

from draft.models import (
    DraftCheckpoint,
    DraftHistoryRun,
    HeroDraft,
    HeroDraftChatMessage,
    HeroDraftEvent,
)


class HeroDraftEventInline(admin.TabularInline):
    model = HeroDraftEvent
    extra = 0
    readonly_fields = ["event_type", "draft_team", "metadata", "created_at"]
    can_delete = False

    def has_add_permission(
        self, request: HttpRequest, obj: HeroDraft | None = None
    ) -> bool:
        return False


class HeroDraftAdmin(admin.ModelAdmin):
    list_display = ["id", "game", "state", "created_at", "updated_at"]
    list_filter = ["state", "created_at"]
    search_fields = ["id", "game__id"]
    readonly_fields = ["created_at", "updated_at"]
    inlines = [HeroDraftEventInline]


class HeroDraftEventAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "draft",
        "event_type",
        "get_team_name",
        "get_captain",
        "created_at",
    ]
    list_filter = ["event_type", "created_at"]
    search_fields = ["draft__id", "draft_team__tournament_team__name"]
    readonly_fields = ["draft", "event_type", "draft_team", "metadata", "created_at"]
    date_hierarchy = "created_at"

    def get_team_name(self, obj: HeroDraftEvent) -> str:
        if obj.draft_team and obj.draft_team.tournament_team:
            return obj.draft_team.tournament_team.name
        return "-"

    get_team_name.short_description = "Team"

    def get_captain(self, obj: HeroDraftEvent) -> str:
        if obj.draft_team and obj.draft_team.tournament_team:
            captain = obj.draft_team.tournament_team.captain
            if captain:
                return captain.username
        return "-"

    get_captain.short_description = "Captain"


class HeroDraftChatMessageAdmin(admin.ModelAdmin):
    list_display = ("draft", "channel", "team", "sender", "kind", "created_at")
    list_select_related = ("draft", "team", "sender")
    list_filter = ("channel", "kind")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: HeroDraftChatMessage | None = None
    ) -> bool:
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: HeroDraftChatMessage | None = None
    ) -> bool:
        return False


class ReadOnlyHistoryAdmin(admin.ModelAdmin):
    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: Model | None = None
    ) -> bool:
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: Model | None = None
    ) -> bool:
        return False


class DraftHistoryRunAdmin(ReadOnlyHistoryAdmin):
    list_display = ("id", "draft_identity_id", "tournament_id", "origin", "recorded_at")
    list_filter = ("origin",)


class DraftCheckpointAdmin(ReadOnlyHistoryAdmin):
    list_display = ("id", "run", "sequence", "kind", "round_id", "recorded_at")
    list_filter = ("kind",)


admin.site.register(DraftHistoryRun, DraftHistoryRunAdmin)
admin.site.register(DraftCheckpoint, DraftCheckpointAdmin)
admin.site.register(HeroDraft, HeroDraftAdmin)
admin.site.register(HeroDraftEvent, HeroDraftEventAdmin)
admin.site.register(HeroDraftChatMessage, HeroDraftChatMessageAdmin)
