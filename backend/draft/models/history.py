import uuid

from django.core.exceptions import ValidationError
from django.db import models

from tournament.models.immutable import ImmutableModel
from tournament.models.team_state import TeamState
from tournament.state_types import RecordedScope

CHECKPOINT_SCHEMA_VERSION: int = 1

_ROUND_KEYS: frozenset[str] = frozenset(
    {
        "round_id",
        "pick_number",
        "pick_phase",
        "team_id",
        "captain_id",
        "choice_id",
        "was_tie",
        "tie_roll_data",
    }
)
_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "draft_style",
        "team_states",
        "rounds",
        "previous_checkpoint_id",
        "superseded_checkpoint_id",
        "transition",
    }
)


class DraftRunOrigin(models.TextChoices):
    NEW_RUN = "new_run", "New run"
    RESUMED_AT_ROLLOUT = "resumed_at_rollout", "Resumed at rollout"


class CheckpointKind(models.TextChoices):
    INITIALIZED = "initialized", "Initialized"
    PICK_COMMITTED = "pick_committed", "Pick committed"
    PICK_UNDONE = "pick_undone", "Pick undone"
    PICK_SKIPPED = "pick_skipped", "Pick skipped"
    ROSTER_REBUILT = "roster_rebuilt", "Roster rebuilt"


class HistoryAvailability(models.TextChoices):
    CAPTURED = "captured", "Captured"
    UNAVAILABLE_PRE_CAPTURE = "unavailable_pre_capture", "Unavailable before capture"
    NOT_PICKED = "not_picked", "Not picked"


def round_history_availability(choice_id: int | None, captured: bool) -> str:
    if choice_id is None:
        return HistoryAvailability.NOT_PICKED
    if captured:
        return HistoryAvailability.CAPTURED
    return HistoryAvailability.UNAVAILABLE_PRE_CAPTURE


class DraftHistoryRun(ImmutableModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    draft_identity_id = models.PositiveIntegerField()
    tournament_id = models.PositiveIntegerField(null=True, blank=True)
    league_id = models.PositiveIntegerField(null=True, blank=True)
    organization_id = models.PositiveIntegerField(null=True, blank=True)
    draft_style = models.CharField(max_length=10)
    origin = models.CharField(max_length=32, choices=DraftRunOrigin.choices)
    actor_id = models.PositiveIntegerField(null=True, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta(ImmutableModel.Meta):
        indexes = [
            models.Index(
                fields=["draft_identity_id", "recorded_at"],
                name="draft_run_identity_recorded",
            ),
            models.Index(
                fields=["tournament_id", "recorded_at"],
                name="draft_run_scope_recorded",
            ),
        ]

    @property
    def scope(self) -> RecordedScope:
        return RecordedScope(self.organization_id, self.league_id, self.tournament_id)

    def clean(self) -> None:
        super().clean()
        if self.origin not in DraftRunOrigin.values or not self.draft_style:
            raise ValidationError("Invalid draft run metadata.")


def _optional_int(value: object) -> bool:
    return value is None or type(value) is int


def validate_checkpoint_context(context: object) -> None:
    if not isinstance(context, dict) or set(context) != _CONTEXT_KEYS:
        raise ValidationError("Invalid checkpoint context fields.")
    if context["schema_version"] != CHECKPOINT_SCHEMA_VERSION:
        raise ValidationError("Unsupported checkpoint context schema.")
    if not isinstance(context["draft_style"], str):
        raise ValidationError("Invalid checkpoint draft style.")
    states = context["team_states"]
    if not isinstance(states, dict) or not all(
        isinstance(key, str) and key.isdigit() and isinstance(value, str)
        for key, value in states.items()
    ):
        raise ValidationError("Invalid checkpoint team state map.")
    rounds = context["rounds"]
    if not isinstance(rounds, list) or not all(
        isinstance(row, dict) and set(row) == _ROUND_KEYS for row in rounds
    ):
        raise ValidationError("Invalid checkpoint rounds.")
    for row in rounds:
        if not all(
            _optional_int(row[key])
            for key in ("round_id", "team_id", "captain_id", "choice_id")
        ) or not (
            type(row["pick_number"]) is int
            and type(row["pick_phase"]) is int
            and type(row["was_tie"]) is bool
        ):
            raise ValidationError("Invalid checkpoint round facts.")
    numbers = [row["pick_number"] for row in rounds]
    if numbers != sorted(numbers):
        raise ValidationError("Checkpoint rounds must be in pick order.")
    for key in ("previous_checkpoint_id", "superseded_checkpoint_id"):
        if context[key] is not None and not isinstance(context[key], str):
            raise ValidationError(f"Invalid {key}.")
    if not isinstance(context["transition"], dict):
        raise ValidationError("Invalid checkpoint transition facts.")


class DraftCheckpoint(ImmutableModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(
        DraftHistoryRun, on_delete=models.PROTECT, related_name="checkpoints"
    )
    sequence = models.PositiveIntegerField()
    kind = models.CharField(max_length=32, choices=CheckpointKind.choices)
    recorded_at = models.DateTimeField(auto_now_add=True)
    round_id = models.PositiveIntegerField(null=True, blank=True)
    pick_number = models.PositiveIntegerField(null=True, blank=True)
    pick_phase = models.PositiveIntegerField(null=True, blank=True)
    picker_id = models.PositiveIntegerField(null=True, blank=True)
    drafting_team_id = models.PositiveIntegerField(null=True, blank=True)
    choice_id = models.PositiveIntegerField(null=True, blank=True)
    actor_id = models.PositiveIntegerField(null=True, blank=True)
    tie_facts = models.JSONField(null=True, blank=True)
    context = models.JSONField()

    class Meta(ImmutableModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["run", "sequence"], name="draft_checkpoint_unique_sequence"
            ),
            models.CheckConstraint(
                condition=models.Q(sequence__gte=1),
                name="draft_checkpoint_positive_sequence",
            ),
        ]
        indexes = [
            models.Index(
                fields=["run", "round_id", "sequence"],
                name="draft_checkpoint_round",
            )
        ]

    def team_state_ids(self) -> dict[int, str]:
        return {int(key): value for key, value in self.context["team_states"].items()}

    def clean(self) -> None:
        super().clean()
        if self.kind not in CheckpointKind.values or self.sequence < 1:
            raise ValidationError("Invalid checkpoint metadata.")
        validate_checkpoint_context(self.context)
        expected = self.team_state_ids()
        try:
            keys = [uuid.UUID(value) for value in expected.values()]
        except ValueError as exc:
            raise ValidationError("Invalid checkpoint state identifier.") from exc
        found: dict[uuid.UUID, int] = dict(
            TeamState.objects.using(self._state.db or "default")
            .filter(pk__in=keys)
            .values_list("pk", "team_identity_id")
        )
        if len(found) != len(set(keys)) or any(
            found.get(uuid.UUID(value)) != team_id
            for team_id, value in expected.items()
        ):
            raise ValidationError("Checkpoint references unknown team states.")
