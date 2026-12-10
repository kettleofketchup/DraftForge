import uuid
from typing import TypedDict

from django.core.exceptions import ValidationError
from django.db import models

from tournament.models.immutable import ImmutableModel
from tournament.models.team_state import TeamState
from tournament.state_types import RatingContext, RecordedScope

CHECKPOINT_SCHEMA_VERSION: int = 2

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
_CONTEXT_KEYS_V1: frozenset[str] = frozenset(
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
_CONTEXT_KEYS: frozenset[str] = _CONTEXT_KEYS_V1 | {"available_pool"}
_POOL_KEYS: frozenset[str] = frozenset({"basis", "rating_context", "players"})
_POOL_PLAYER_KEYS: frozenset[str] = frozenset({"user_id", "draft_mmr"})
_RATING_CONTEXT_KEYS: frozenset[str] = frozenset(RatingContext.__annotations__)

# Same shape as the team-state payload's rating context it must equal.
PoolRatingContext = RatingContext


class PoolPlayer(TypedDict):
    user_id: int
    draft_mmr: int


class AvailablePoolSnapshot(TypedDict):
    basis: str
    rating_context: PoolRatingContext
    players: list[PoolPlayer]


class DraftRunOrigin(models.TextChoices):
    NEW_RUN = "new_run", "New run"
    RESUMED_AT_ROLLOUT = "resumed_at_rollout", "Resumed at rollout"


class CheckpointKind(models.TextChoices):
    INITIALIZED = "initialized", "Initialized"
    PICK_COMMITTED = "pick_committed", "Pick committed"
    PICK_UNDONE = "pick_undone", "Pick undone"
    PICK_SKIPPED = "pick_skipped", "Pick skipped"
    ROSTER_REBUILT = "roster_rebuilt", "Roster rebuilt"


class PoolBasis(models.TextChoices):
    BEFORE_PICK = "before_pick", "Before pick"
    AT_CHECKPOINT = "at_checkpoint", "At checkpoint"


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


def validate_available_pool(pool: object) -> None:
    if not isinstance(pool, dict) or set(pool) != _POOL_KEYS:
        raise ValidationError("Invalid available pool fields.")
    if pool["basis"] not in PoolBasis.values:
        raise ValidationError("Invalid available pool basis.")
    context = pool["rating_context"]
    if (
        not isinstance(context, dict)
        or set(context) != _RATING_CONTEXT_KEYS
        or not _optional_int(context["organization_id"])
        or not _optional_int(context["league_id"])
        or type(context["game_type"]) is not int
    ):
        raise ValidationError("Invalid available pool rating context.")
    players = pool["players"]
    if not isinstance(players, list) or not all(
        isinstance(row, dict)
        and set(row) == _POOL_PLAYER_KEYS
        and type(row["user_id"]) is int
        and row["user_id"] > 0
        and type(row["draft_mmr"]) is int
        for row in players
    ):
        raise ValidationError("Invalid available pool players.")
    ids = [row["user_id"] for row in players]
    if any(later <= earlier for earlier, later in zip(ids, ids[1:])):
        raise ValidationError("Available pool players must be sorted distinct IDs.")
    if context["organization_id"] is None and any(row["draft_mmr"] for row in players):
        raise ValidationError("Available pool has ratings without an organization.")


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
    validate_available_pool(context["available_pool"])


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

    @property
    def schema_version(self) -> int:
        return self.context["schema_version"]

    @property
    def available_pool(self) -> AvailablePoolSnapshot | None:
        if self.schema_version < 2:
            return None
        return self.context["available_pool"]

    def clean(self) -> None:
        super().clean()
        if self.kind not in CheckpointKind.values or self.sequence < 1:
            raise ValidationError("Invalid checkpoint metadata.")
        validate_checkpoint_context(self.context)
        pool = self.context["available_pool"]
        before_pick = self.kind == CheckpointKind.PICK_COMMITTED
        if (pool["basis"] == PoolBasis.BEFORE_PICK) != before_pick:
            raise ValidationError("Available pool basis does not match the kind.")
        if (
            before_pick
            and self.choice_id is not None
            and self.choice_id not in {row["user_id"] for row in pool["players"]}
        ):
            raise ValidationError("The pick's choice is missing from its pool.")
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
