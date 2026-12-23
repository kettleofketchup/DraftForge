from django.conf import settings
from django.db import models


class LeagueSeasonSettings(models.Model):
    league = models.OneToOneField(
        "league.League", on_delete=models.CASCADE, related_name="season_settings"
    )
    enabled = models.BooleanField(default=False)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="season_settings_updated",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "League season settings"
        verbose_name_plural = "League season settings"

    def __str__(self) -> str:
        return f"Seasons {'on' if self.enabled else 'off'} for league {self.league_id}"
