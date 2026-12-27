from django.conf import settings
from django.db import models
from django.db.models import F, Q

from seasons import types
from seasons.models.choices import (
    MatchStage,
    MatchStatus,
    NextSlot,
    ProposalStatus,
    ReportResponse,
)


class SeasonMatch(models.Model):
    season = models.ForeignKey(
        "seasons.Season", on_delete=models.CASCADE, related_name="matches"
    )
    division = models.ForeignKey(
        "seasons.Division", on_delete=models.RESTRICT, related_name="matches"
    )
    stage = models.CharField(
        max_length=16, choices=MatchStage.choices, default=MatchStage.REGULAR
    )
    round = models.PositiveSmallIntegerField()
    position = models.PositiveSmallIntegerField()
    team_a = models.ForeignKey(
        "seasons.SeasonTeam",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="matches_as_a",
    )
    team_b = models.ForeignKey(
        "seasons.SeasonTeam",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="matches_as_b",
    )
    best_of = models.PositiveSmallIntegerField()
    default_slot_at = models.DateTimeField(null=True, blank=True)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=16, choices=MatchStatus.choices, default=MatchStatus.SCHEDULED
    )
    reported_games = models.JSONField(null=True, blank=True)
    team_a_wins = models.PositiveSmallIntegerField(default=0)
    team_b_wins = models.PositiveSmallIntegerField(default=0)
    winner = models.ForeignKey(
        "seasons.SeasonTeam",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="matches_won",
    )
    forfeit_by = models.ForeignKey(
        "seasons.SeasonTeam",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="matches_forfeited",
    )
    double_forfeit = models.BooleanField(default=False)
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="season_matches_reported",
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="season_matches_confirmed",
    )
    reported_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    reported_by_team = models.ForeignKey(
        "seasons.SeasonTeam",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="season_matches_reported_by_team",
    )
    report_response = models.CharField(
        max_length=16, choices=ReportResponse.choices, blank=True, default=""
    )
    report_dispute_reason = models.TextField(
        blank=True, default="", max_length=types.DISPUTE_REASON_MAX
    )
    next_match = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="previous_matches",
    )
    next_slot = models.CharField(
        max_length=1, choices=NextSlot.choices, null=True, blank=True
    )

    class Meta:
        ordering = ["season_id", "stage", "round", "division_id", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["division", "stage", "round", "position"],
                name="seasons_match_slot_uniq",
            ),
            models.CheckConstraint(
                condition=~Q(team_a=F("team_b")),
                name="seasons_match_distinct_teams",
            ),
            models.CheckConstraint(
                condition=Q(stage=MatchStage.PLAYOFF) | Q(team_a__isnull=False),
                name="seasons_match_regular_has_team_a",
            ),
            models.CheckConstraint(
                condition=Q(double_forfeit=False)
                | Q(forfeit_by__isnull=True, stage=MatchStage.REGULAR),
                name="seasons_match_double_forfeit_regular",
            ),
        ]
        indexes = [
            models.Index(
                fields=["season", "stage", "round"], name="seasons_match_round_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.stage} round {self.round} #{self.position}"


class SeasonGame(models.Model):
    match = models.ForeignKey(
        SeasonMatch, on_delete=models.CASCADE, related_name="games"
    )
    number = models.PositiveSmallIntegerField()
    winner = models.ForeignKey(
        "seasons.SeasonTeam", on_delete=models.RESTRICT, related_name="games_won"
    )
    steam_match_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["match_id", "number"]
        constraints = [
            models.UniqueConstraint(
                fields=["match", "number"], name="seasons_game_match_number_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"Game {self.number} of match {self.match_id}"


class RescheduleProposal(models.Model):
    match = models.ForeignKey(
        SeasonMatch, on_delete=models.CASCADE, related_name="reschedule_proposals"
    )
    proposed_by_team = models.ForeignKey(
        "seasons.SeasonTeam",
        on_delete=models.RESTRICT,
        related_name="reschedule_proposals",
    )
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reschedules_proposed",
    )
    proposed_at = models.DateTimeField()
    status = models.CharField(
        max_length=16, choices=ProposalStatus.choices, default=ProposalStatus.PENDING
    )
    responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reschedules_responded",
    )
    responded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["match_id", "-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["match"],
                condition=Q(status=ProposalStatus.PENDING),
                name="seasons_proposal_one_pending",
            ),
        ]

    def __str__(self) -> str:
        return f"Reschedule {self.pk} for match {self.match_id}"
