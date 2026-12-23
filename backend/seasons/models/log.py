from django.conf import settings
from django.db import models

from seasons import types
from seasons.log_actions import SeasonLogAction


class SeasonLog(models.Model):
    season = models.ForeignKey(
        "seasons.Season", on_delete=models.CASCADE, related_name="logs"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="season_log_actions",
    )
    action = models.CharField(
        max_length=types.LOG_ACTION_MAX, choices=SeasonLogAction.choices
    )
    target_team = models.ForeignKey(
        "seasons.SeasonTeam",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="log_entries",
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="season_log_targets",
    )
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(
                fields=["season", "created_at"], name="seasons_log_season_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.action} on season {self.season_id}"
