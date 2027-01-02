import datetime

from django.core.validators import MaxValueValidator
from django.db import models

from seasons import types
from seasons.models.choices import (
    MATCH_BEST_OF_CHOICES,
    PLAYOFF_BEST_OF_CHOICES,
    PLAYOFF_SIZE_CHOICES,
    PointsModel,
    SeasonFormat,
)
from seasons.notices.schemas import default_notifications


def default_tiebreakers() -> list[str]:
    return list(types.DEFAULT_TIEBREAKERS_ROUND_ROBIN)


class SeasonConfigFields(models.Model):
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

    notifications = models.JSONField(default=default_notifications)

    class Meta:
        abstract = True
