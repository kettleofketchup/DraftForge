"""Display-safe draft run and checkpoint envelopes with batched state hydration."""

from collections.abc import Callable, Iterable, Sequence
from typing import Any
from uuid import UUID

from draft.models import (
    CheckpointKind,
    DraftCheckpoint,
    DraftHistoryRun,
    round_history_availability,
)
from tournament.models import TeamState
from tournament.serializers.team_state import (
    hydrate_people,
    state_envelope,
    state_person_ids,
)
from tournament.state_types import RecordedScope

_TRANSITION_PERSON_KEYS: tuple[str, ...] = ("undone_choice_id", "skipped_captain_id")

PickedRounds = dict[int, list[tuple[int, str, int | None]]]


def _timestamp(value: Any) -> str:
    return value.isoformat().replace("+00:00", "Z")


def run_envelope(
    run: DraftHistoryRun, *, latest_sequence: int | None, is_active: bool
) -> dict[str, Any]:
    return {
        "id": str(run.pk),
        "origin": run.origin,
        "draft_style": run.draft_style,
        "recorded_at": _timestamp(run.recorded_at),
        "latest_sequence": latest_sequence,
        "is_active": is_active,
    }


def picked_rounds(run_id: UUID, upto: int) -> PickedRounds:
    """Each round's committed picks in a run, up to ``upto``, in sequence order."""
    rows = (
        DraftCheckpoint.objects.filter(
            run_id=run_id, kind=CheckpointKind.PICK_COMMITTED, sequence__lte=upto
        )
        .exclude(round_id=None)
        .order_by("sequence")
        .values_list("round_id", "sequence", "pk", "choice_id")
    )
    found: PickedRounds = {}
    for round_id, sequence, pk, choice_id in rows:
        found.setdefault(round_id, []).append((sequence, str(pk), choice_id))
    return found


def _captured(picks: PickedRounds, round_id: int | None, sequence: int) -> bool:
    return round_id is not None and any(
        s <= sequence for s, _, _ in picks.get(round_id, ())
    )


def _committed_checkpoint_id(
    picks: PickedRounds, row: dict[str, Any], sequence: int
) -> str | None:
    choice_id = row["choice_id"]
    if choice_id is None or row["round_id"] is None:
        return None
    matches = [
        pk
        for s, pk, choice in picks.get(row["round_id"], ())
        if s <= sequence and choice == choice_id
    ]
    return matches[-1] if matches else None


def _pool_envelope(
    checkpoint: DraftCheckpoint, *, include_pool_players: bool
) -> dict[str, Any]:
    pool = checkpoint.available_pool
    if pool is None:
        return {"status": "not_recorded"}
    if not include_pool_players:
        return {
            "status": "recorded_summary",
            "basis": pool["basis"],
            "size": len(pool["players"]),
        }
    return {
        "status": "recorded",
        "basis": pool["basis"],
        "rating_context": pool["rating_context"],
        "players": pool["players"],
    }


def checkpoint_envelope(
    checkpoint: DraftCheckpoint,
    *,
    readable: set[str],
    picks: PickedRounds,
    include_pool_players: bool,
) -> dict[str, Any]:
    context = checkpoint.context
    return {
        "id": str(checkpoint.pk),
        "run_id": str(checkpoint.run_id),
        "sequence": checkpoint.sequence,
        "kind": checkpoint.kind,
        "recorded_at": _timestamp(checkpoint.recorded_at),
        "round_id": checkpoint.round_id,
        "pick_number": checkpoint.pick_number,
        "pick_phase": checkpoint.pick_phase,
        "picker_id": checkpoint.picker_id,
        "drafting_team_id": checkpoint.drafting_team_id,
        "choice_id": checkpoint.choice_id,
        "tie_facts": checkpoint.tie_facts,
        "draft_style": context["draft_style"],
        "team_states": {
            team_id: state_id if state_id in readable else None
            for team_id, state_id in context["team_states"].items()
        },
        "rounds": [
            {
                **row,
                "history_availability": round_history_availability(
                    row["choice_id"],
                    _captured(picks, row["round_id"], checkpoint.sequence),
                ),
                "committed_checkpoint_id": _committed_checkpoint_id(
                    picks, row, checkpoint.sequence
                ),
            }
            for row in context["rounds"]
        ],
        "previous_checkpoint_id": context["previous_checkpoint_id"],
        "superseded_checkpoint_id": context["superseded_checkpoint_id"],
        "transition": context["transition"],
        "schema_version": checkpoint.schema_version,
        "available_pool": _pool_envelope(
            checkpoint, include_pool_players=include_pool_players
        ),
    }


def _checkpoint_person_ids(
    checkpoint: DraftCheckpoint, *, include_pool_players: bool
) -> set[int]:
    context = checkpoint.context
    ids = {checkpoint.picker_id, checkpoint.choice_id}
    for row in context["rounds"]:
        ids.update((row["captain_id"], row["choice_id"]))
    transition = context["transition"]
    ids.update(transition.get(key) for key in _TRANSITION_PERSON_KEYS)
    pool = checkpoint.available_pool
    if include_pool_players and pool is not None:
        ids.update(player["user_id"] for player in pool["players"])
    return {pk for pk in ids if type(pk) is int}


def serialize_checkpoints(
    checkpoints: Sequence[DraftCheckpoint],
    *,
    can_read: Callable[[RecordedScope], bool],
    include_pool_players: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Checkpoint envelopes plus the readable states and people they reference."""
    state_ids = {
        state_id
        for checkpoint in checkpoints
        for state_id in checkpoint.context["team_states"].values()
    }
    states = _readable_states(state_ids, can_read)
    readable = {str(state.pk) for state in states}
    picks = (
        picked_rounds(checkpoints[0].run_id, checkpoints[-1].sequence)
        if checkpoints
        else {}
    )
    people_ids = state_person_ids(states)
    for checkpoint in checkpoints:
        people_ids |= _checkpoint_person_ids(
            checkpoint, include_pool_players=include_pool_players
        )
    return (
        [
            checkpoint_envelope(
                checkpoint,
                readable=readable,
                picks=picks,
                include_pool_players=include_pool_players,
            )
            for checkpoint in checkpoints
        ],
        {str(state.pk): state_envelope(state) for state in states},
        hydrate_people(people_ids),
    )


def _readable_states(
    state_ids: Iterable[str], can_read: Callable[[RecordedScope], bool]
) -> list[TeamState]:
    ids = sorted(set(state_ids))
    if not ids:
        return []
    return [
        state
        for state in TeamState.objects.filter(pk__in=ids).order_by("pk")
        if can_read(state.scope)
    ]
