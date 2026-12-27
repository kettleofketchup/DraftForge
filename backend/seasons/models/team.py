from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from seasons import types
from seasons.models.choices import LeftReason, MemberRole, TeamStatus


class SeasonTeam(models.Model):
    season = models.ForeignKey(
        "seasons.Season", on_delete=models.CASCADE, related_name="teams"
    )
    division = models.ForeignKey(
        "seasons.Division",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="teams",
    )
    name = models.CharField(max_length=types.TEAM_NAME_MAX)
    captain = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="captained_season_teams",
    )
    status = models.CharField(
        max_length=16,
        choices=TeamStatus.choices,
        default=TeamStatus.PENDING,
        db_index=True,
    )
    status_reason = models.TextField(
        blank=True, default="", max_length=types.TEAM_STATUS_REASON_MAX
    )
    seed = models.PositiveSmallIntegerField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    registered_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="season_team_decisions",
    )

    class Meta:
        ordering = ["season_id", "pk"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "season",
                condition=Q(status__in=list(types.ACTIVE_TEAM_STATUSES)),
                name="seasons_team_active_name_uniq",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SeasonTeamMember(models.Model):
    team = models.ForeignKey(
        SeasonTeam, on_delete=models.CASCADE, related_name="members"
    )
    season = models.ForeignKey(
        "seasons.Season", on_delete=models.CASCADE, related_name="memberships"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="season_memberships",
    )
    role = models.CharField(
        max_length=16, choices=MemberRole.choices, default=MemberRole.PLAYER
    )
    active = models.BooleanField(default=True, db_index=True)
    left_at = models.DateTimeField(null=True, blank=True)
    left_reason = models.CharField(
        max_length=16, choices=LeftReason.choices, blank=True, default=""
    )
    added_at = models.DateTimeField(auto_now_add=True)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="season_members_added",
    )

    class Meta:
        ordering = ["team_id", "added_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["season", "user"],
                condition=Q(active=True),
                name="seasons_member_one_active_team",
            ),
            models.CheckConstraint(
                condition=Q(active=False) | Q(user__isnull=False),
                name="seasons_member_active_has_user",
            ),
            models.CheckConstraint(
                condition=Q(active=True) | ~Q(left_reason=""),
                name="seasons_member_inactive_has_reason",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.season_id = self.team.season_id
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "season" not in update_fields:
            kwargs["update_fields"] = [*update_fields, "season"]
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.user_id} on {self.team_id}"
