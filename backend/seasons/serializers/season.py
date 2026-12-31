from datetime import datetime
from typing import Any

from django.utils import timezone
from rest_framework import serializers

from seasons.models import Division, Season, SeasonTeam, SeasonTeamMember
from seasons.permissions import can_manage, can_register, can_staff, is_captain
from seasons.selectors import ACTIVE_TEAM_STATUSES, roster_locked
from seasons.serializers.match import team_slim
from seasons.services.playoffs import season_champion
from seasons.services.rounds import season_current_round, total_regular_rounds

SEASON_CONFIG_FIELDS: tuple[str, ...] = (
    "registration_opens_at",
    "registration_closes_at",
    "roster_lock_at",
    "season_starts_at",
    "roster_min",
    "roster_max",
    "team_mmr_total_cap",
    "player_mmr_cap",
    "format",
    "swiss_rounds",
    "match_best_of",
    "points_model",
    "tiebreakers",
    "match_weekday",
    "match_time",
    "timezone",
    "reschedule_window_days",
    "playoff_size",
    "playoff_best_of",
)


class DivisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Division
        fields = (
            "pk",
            "name",
            "order",
            "is_default",
            "team_mmr_total_cap",
            "player_mmr_cap",
        )
        read_only_fields = fields


def _now(context: dict[str, Any]) -> datetime:
    return context.get("now") or timezone.now()


def _team_count(season: Season) -> int:
    count = getattr(season, "team_count", None)
    if count is None:
        raise ValueError("season queryset needs selectors.with_team_count")
    return int(count)


class SeasonDetailSerializer(serializers.ModelSerializer):
    league_id = serializers.IntegerField(read_only=True)
    divisions = DivisionSerializer(many=True, read_only=True)
    team_count = serializers.SerializerMethodField()
    current_round = serializers.SerializerMethodField()
    viewer = serializers.SerializerMethodField()

    class Meta:
        model = Season
        fields = (
            "pk",
            "league_id",
            "number",
            "name",
            "description",
            "status",
            *SEASON_CONFIG_FIELDS,
            "divisions",
            "team_count",
            "current_round",
            "viewer",
        )
        read_only_fields = fields

    def get_team_count(self, season: Season) -> int:
        return _team_count(season)

    def get_current_round(self, season: Season) -> int | None:
        return season_current_round(season, _now(self.context))

    def get_viewer(self, season: Season) -> dict[str, Any]:
        user = self.context["request"].user
        authenticated = bool(user and user.is_authenticated)
        now = self.context.get("now") or timezone.now()
        team_id: int | None = None
        captain = False
        if authenticated:
            team_id = (
                SeasonTeamMember.objects.filter(
                    season=season, user_id=user.pk, active=True
                )
                .values_list("team_id", flat=True)
                .first()
            )
            team = SeasonTeam.objects.filter(
                season=season, captain_id=user.pk, status__in=ACTIVE_TEAM_STATUSES
            ).first()
            if team is not None:
                team.season = season
                captain = is_captain(user, team)
        return {
            "pk": user.pk if authenticated else None,
            "can_manage": can_manage(user, season.league),
            "can_staff": can_staff(user, season.league),
            "team_id": team_id,
            "is_captain": captain,
            "can_register": can_register(user, season, now),
            "roster_locked": roster_locked(season, now),
        }


class SeasonListItemSerializer(serializers.ModelSerializer):
    team_count = serializers.SerializerMethodField()
    current_round = serializers.SerializerMethodField()
    total_regular_rounds = serializers.SerializerMethodField()
    viewer_can_register = serializers.SerializerMethodField()
    champion = serializers.SerializerMethodField()

    class Meta:
        model = Season
        fields = (
            "pk",
            "number",
            "name",
            "status",
            "registration_closes_at",
            "season_starts_at",
            "format",
            "team_count",
            "current_round",
            "total_regular_rounds",
            "viewer_can_register",
            "champion",
        )
        read_only_fields = fields

    def get_team_count(self, season: Season) -> int:
        return _team_count(season)

    def get_current_round(self, season: Season) -> int | None:
        return season_current_round(season, _now(self.context))

    def get_total_regular_rounds(self, season: Season) -> int | None:
        return total_regular_rounds(season)

    def get_viewer_can_register(self, season: Season) -> bool:
        now = self.context.get("now") or timezone.now()
        return can_register(self.context["request"].user, season, now)

    def get_champion(self, season: Season) -> dict[str, Any] | None:
        team = season_champion(season, _now(self.context))
        return team_slim(team)
