from typing import Any

from django.contrib import admin
from django.http import HttpRequest

from seasons.models import (
    Division,
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonGame,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


@admin.register(LeagueSeasonSettings)
class LeagueSeasonSettingsAdmin(admin.ModelAdmin):
    list_display = ["league", "enabled", "updated_by", "updated_at"]
    list_filter = ["enabled"]
    raw_id_fields = ["league", "updated_by"]
    readonly_fields = ["updated_by", "updated_at"]


@admin.register(Season)
class SeasonAdmin(ReadOnlyAdmin):
    list_display = ["name", "league", "number", "status", "format", "created_at"]
    list_filter = ["status", "format"]
    search_fields = ["name", "league__name"]
    raw_id_fields = ["league", "created_by"]


@admin.register(Division)
class DivisionAdmin(ReadOnlyAdmin):
    list_display = [
        "name",
        "season",
        "order",
        "is_default",
        "team_mmr_total_cap",
        "player_mmr_cap",
    ]
    raw_id_fields = ["season"]


@admin.register(SeasonTeam)
class SeasonTeamAdmin(ReadOnlyAdmin):
    list_display = ["name", "season", "division", "captain", "status"]
    list_filter = ["status"]
    search_fields = ["name", "captain__username"]
    raw_id_fields = ["season", "division", "captain", "decided_by"]


@admin.register(SeasonTeamMember)
class SeasonTeamMemberAdmin(ReadOnlyAdmin):
    list_display = ["user", "team", "season", "role", "active", "left_reason"]
    list_filter = ["active", "role", "left_reason"]
    search_fields = ["user__username", "team__name"]
    raw_id_fields = ["team", "season", "user", "added_by"]


@admin.register(SeasonMatch)
class SeasonMatchAdmin(ReadOnlyAdmin):
    list_display = [
        "season",
        "division",
        "stage",
        "round",
        "position",
        "team_a",
        "team_b",
        "status",
        "scheduled_at",
    ]
    list_filter = ["stage", "status"]
    raw_id_fields = [
        "season",
        "division",
        "team_a",
        "team_b",
        "winner",
        "forfeit_by",
        "reported_by",
        "confirmed_by",
        "reported_by_team",
        "next_match",
    ]


@admin.register(SeasonGame)
class SeasonGameAdmin(ReadOnlyAdmin):
    list_display = ["match", "number", "winner", "steam_match_id"]
    raw_id_fields = ["match", "winner"]


@admin.register(RescheduleProposal)
class RescheduleProposalAdmin(ReadOnlyAdmin):
    list_display = ["match", "proposed_by_team", "proposed_at", "status"]
    list_filter = ["status"]
    raw_id_fields = ["match", "proposed_by_team", "proposed_by", "responded_by"]


@admin.register(SeasonLog)
class SeasonLogAdmin(ReadOnlyAdmin):
    list_display = ["season", "action", "actor", "target_team", "created_at"]
    list_filter = ["action"]
    raw_id_fields = ["season", "actor", "target_team", "target_user"]
