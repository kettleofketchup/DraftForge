from django.db import models
from django.db.models import Q

from seasons import types
from seasons.models.config import SeasonConfigFields


class SeasonTemplate(SeasonConfigFields):
    league = models.ForeignKey(
        "league.League", on_delete=models.CASCADE, related_name="season_templates"
    )
    name = models.CharField(max_length=types.TEMPLATE_NAME_MAX)
    description = models.TextField(
        blank=True, default="", max_length=types.TEMPLATE_DESCRIPTION_MAX
    )
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["league_id", "-is_default", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["league", "name"], name="seasons_template_league_name_uniq"
            ),
            models.UniqueConstraint(
                fields=["league"],
                condition=Q(is_default=True),
                name="seasons_template_one_default",
            ),
            models.CheckConstraint(
                condition=Q(match_weekday__lte=6),
                name="seasons_template_weekday_range",
            ),
        ]

    def __str__(self) -> str:
        return self.name
