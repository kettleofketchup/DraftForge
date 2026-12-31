import datetime

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models
from django.db.models import Q

from seasons import types
from seasons.models.choices import (
    MATCH_BEST_OF_CHOICES,
    PLAYOFF_BEST_OF_CHOICES,
    PLAYOFF_SIZE_CHOICES,
    PointsModel,
    SeasonFormat,
    SeasonStatus,
)


def default_tiebreakers() -> list[str]:
    return list(types.DEFAULT_TIEBREAKERS_ROUND_ROBIN)


class Season(models.Model):
    league = models.ForeignKey(
        "league.League", on_delete=models.CASCADE, related_name="seasons"
    )
    number = models.PositiveIntegerField()
    name = models.CharField(max_length=types.SEASON_NAME_MAX, blank=True, default="")
    description = models.TextField(
        blank=True, default="", max_length=types.SEASON_DESCRIPTION_MAX
    )
    status = models.CharField(
        max_length=32,
        choices=SeasonStatus.choices,
        default=SeasonStatus.DRAFT,
        db_index=True,
    )
    registration_opens_at = models.DateTimeField(null=True, blank=True)
    registration_closes_at = models.DateTimeField(null=True, blank=True)
    roster_lock_at = models.DateTimeField(null=True, blank=True)
    season_starts_at = models.DateTimeField(null=True, blank=True)

    roster_min = models.PositiveSmallIntegerField(default=5)
    roster_max = models.PositiveSmallIntegerField(default=7)
    team_mmr_total_cap = models.PositiveIntegerField(null=True, blank=True)
    player_mmr_cap = models.PositiveIntegerField(null=True, blank=True)

    format = models.CharField(
        max_length=32,
        choices=SeasonFormat.choices,
        default=SeasonFormat.SINGLE_ROUND_ROBIN,
    )
    swiss_rounds = models.PositiveSmallIntegerField(null=True, blank=True)
    match_best_of = models.PositiveSmallIntegerField(
        choices=MATCH_BEST_OF_CHOICES, default=2
    )
    points_model = models.CharField(
        max_length=32, choices=PointsModel.choices, default=PointsModel.GAME_POINTS
    )
    tiebreakers = models.JSONField(default=default_tiebreakers)

    match_weekday = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(6)]
    )
    match_time = models.TimeField(default=datetime.time(19, 0))
    timezone = models.CharField(max_length=types.TIMEZONE_MAX, default="UTC")
    reschedule_window_days = models.PositiveSmallIntegerField(default=3)

    playoff_size = models.PositiveSmallIntegerField(
        choices=PLAYOFF_SIZE_CHOICES, default=0
    )
    playoff_best_of = models.PositiveSmallIntegerField(
        choices=PLAYOFF_BEST_OF_CHOICES, default=3
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="seasons_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["league_id", "-number"]
        constraints = [
            models.UniqueConstraint(
                fields=["league", "number"], name="seasons_season_league_number_uniq"
            ),
            models.CheckConstraint(
                condition=Q(match_weekday__lte=6), name="seasons_season_weekday_range"
            ),
        ]

    def __str__(self) -> str:
        return self.name or f"Season {self.number}"


class Division(models.Model):
    season = models.ForeignKey(
        Season, on_delete=models.CASCADE, related_name="divisions"
    )
    name = models.CharField(max_length=types.DIVISION_NAME_MAX)
    order = models.PositiveSmallIntegerField(default=0)
    team_mmr_total_cap = models.PositiveIntegerField(null=True, blank=True)
    player_mmr_cap = models.PositiveIntegerField(null=True, blank=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["season_id", "order", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["season", "name"], name="seasons_division_season_name_uniq"
            ),
            models.UniqueConstraint(
                fields=["season"],
                condition=Q(is_default=True),
                name="seasons_division_one_default",
            ),
        ]

    def __str__(self) -> str:
        return self.name
