import uuid

from django.core.exceptions import ValidationError
from django.db import models

from tournament.models.immutable import ImmutableModel
from tournament.models.team_state import TeamState
from tournament.state_types import RecordedScope


class LineupKind(models.TextChoices):
    EXPLICIT_LOCK = "explicit_lock", "Explicit lock"
    LOBBY_LOCK = "lobby_lock", "Lobby lock"
    AUTOMATIC_START = "automatic_start", "Automatic start"
    UNPLAYED_RESULT = "unplayed_result", "Unplayed result"
    CORRECTION = "correction", "Correction"
    BRACKET_SAVE = "bracket_save", "Bracket save"


class LineupStatus(models.TextChoices):
    LIVE_PREVIEW = "live_preview", "Live preview"
    LOCKED = "locked", "Locked"
    UNKNOWN_PRE_ROLLOUT = "unknown_pre_rollout", "Unknown before rollout"
    NO_COMPLETE_LINEUP = "no_complete_lineup", "No complete lineup"


class GameLineupRevision(ImmutableModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    game_identity_id = models.PositiveIntegerField()
    tournament_id = models.PositiveIntegerField(null=True, blank=True)
    league_id = models.PositiveIntegerField(null=True, blank=True)
    organization_id = models.PositiveIntegerField(null=True, blank=True)
    version = models.PositiveIntegerField()
    previous = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    kind = models.CharField(max_length=32, choices=LineupKind.choices)
    recorded_at = models.DateTimeField(auto_now_add=True)
    radiant_state = models.ForeignKey(
        TeamState, on_delete=models.PROTECT, related_name="+"
    )
    dire_state = models.ForeignKey(
        TeamState, on_delete=models.PROTECT, related_name="+"
    )
    radiant_team_identity_id = models.PositiveIntegerField()
    dire_team_identity_id = models.PositiveIntegerField()
    actor_id = models.PositiveIntegerField(null=True, blank=True)
    reason = models.TextField(blank=True, default="")

    class Meta(ImmutableModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["game_identity_id", "version"],
                name="game_lineup_unique_version",
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1),
                name="game_lineup_positive_version",
            ),
            models.CheckConstraint(
                condition=~models.Q(
                    radiant_team_identity_id=models.F("dire_team_identity_id")
                ),
                name="game_lineup_distinct_sides",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tournament_id", "recorded_at"],
                name="game_lineup_scope_recorded",
            )
        ]

    @property
    def scope(self) -> RecordedScope:
        return RecordedScope(self.organization_id, self.league_id, self.tournament_id)

    def clean(self) -> None:
        super().clean()
        if self.kind not in LineupKind.values or self.version < 1:
            raise ValidationError("Invalid lineup revision metadata.")
        if self.radiant_team_identity_id == self.dire_team_identity_id:
            raise ValidationError("A lineup needs two distinct teams.")
        for state, team_id in (
            (self.radiant_state, self.radiant_team_identity_id),
            (self.dire_state, self.dire_team_identity_id),
        ):
            if state.team_identity_id != team_id or (
                self.tournament_id is not None
                and state.tournament_id != self.tournament_id
            ):
                raise ValidationError("Lineup state does not belong to its side.")
        previous = self.previous
        if (previous is None) != (self.version == 1) or (
            previous is not None
            and (
                previous.game_identity_id != self.game_identity_id
                or previous.version != self.version - 1
            )
        ):
            raise ValidationError("Lineup revision chain is inconsistent.")
        if self.kind == LineupKind.CORRECTION and (
            self.actor_id is None or not self.reason.strip()
        ):
            raise ValidationError("A lineup correction needs an actor and reason.")
