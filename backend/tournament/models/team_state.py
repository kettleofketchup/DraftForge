import uuid

from django.core.exceptions import ValidationError
from django.db import models

from tournament.models.immutable import ImmutableModel
from tournament.state_types import RecordedScope, validate_team_payload


class TeamStateOrigin(models.TextChoices):
    CREATION = "creation", "Creation"
    ROLLOUT_BASELINE = "rollout_baseline", "Rollout baseline"
    MUTATION = "mutation", "Mutation"
    CAPTURE_REFRESH = "capture_refresh", "Capture refresh"


class TeamState(ImmutableModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    team_identity_id = models.PositiveIntegerField()
    revision = models.PositiveIntegerField()
    schema_version = models.PositiveSmallIntegerField(default=1)
    recorded_at = models.DateTimeField(auto_now_add=True)
    origin = models.CharField(max_length=32, choices=TeamStateOrigin.choices)
    organization_id = models.PositiveIntegerField(null=True, blank=True)
    league_id = models.PositiveIntegerField(null=True, blank=True)
    tournament_id = models.PositiveIntegerField(null=True, blank=True)
    payload = models.JSONField()

    class Meta(ImmutableModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["team_identity_id", "revision"],
                name="team_state_unique_revision",
            ),
            models.CheckConstraint(
                condition=models.Q(revision__gte=1), name="team_state_positive_revision"
            ),
            models.CheckConstraint(
                condition=models.Q(schema_version=1), name="team_state_schema_v1"
            ),
        ]
        indexes = [
            models.Index(
                fields=["tournament_id", "recorded_at"],
                name="team_state_scope_recorded",
            )
        ]

    @property
    def scope(self) -> RecordedScope:
        return RecordedScope(self.organization_id, self.league_id, self.tournament_id)

    def clean(self) -> None:
        super().clean()
        if (
            self.schema_version != 1
            or self.revision < 1
            or self.origin not in TeamStateOrigin.values
        ):
            raise ValidationError("Invalid team state metadata.")
        validate_team_payload(self.payload)
        context = self.payload["rating_context"]
        # Leagueless states recorded before event orgs rated drafts carry no org.
        legacy_unrated = self.league_id is None and context["organization_id"] is None
        if context["league_id"] != self.league_id or (
            context["organization_id"] != self.organization_id and not legacy_unrated
        ):
            raise ValidationError("Team state scope does not match rating context.")
