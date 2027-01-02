"""Immutable draft runs and all-team checkpoints at semantic draft boundaries."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Q

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from draft.models import (
    CheckpointKind,
    Draft,
    DraftCheckpoint,
    DraftHistoryRun,
    DraftRound,
    DraftRunOrigin,
)
from draft.models.history import CHECKPOINT_SCHEMA_VERSION
from draft.round_writes import _owned_round_writes
from draft.services.pool import capture_available_pool, pool_rating_context
from telemetry.logging import get_logger
from tournament.models import Team, Tournament
from tournament.services.team_state_payload import owning_organization
from tournament.services.team_state_recording import ensure_current_team_states

log = get_logger(__name__)


def _using(draft: Draft) -> str:
    return draft._state.db or "default"


@contextmanager
def draft_action(using: str = "default") -> Iterator[None]:
    """Own round assignment writes for one semantic draft operation."""
    with transaction.atomic(using=using), _owned_round_writes(using):
        yield


def start_history_run(
    draft: Draft, *, origin: str, actor_id: int | None = None
) -> DraftHistoryRun:
    using = _using(draft)
    if draft.tournament_id is None:
        raise ValueError("Draft history needs a tournament.")
    with transaction.atomic(using=using):
        scope = (
            Tournament.objects.using(using)
            .nocache()
            .filter(pk=draft.tournament_id)
            .annotate(owner_id=owning_organization())
            .values("league_id", "owner_id")
            .get()
        )
        run = DraftHistoryRun.objects.using(using).create(
            draft_identity_id=draft.pk,
            tournament_id=draft.tournament_id,
            league_id=scope["league_id"],
            organization_id=scope["owner_id"],
            draft_style=draft.draft_style,
            origin=origin,
            actor_id=actor_id,
        )
        Draft.objects.using(using).filter(pk=draft.pk).update(
            active_run=run, history_sequence=0
        )
        draft.active_run = run
        draft.history_sequence = 0
        invalidate_after_commit(draft)
    log.info(
        "draft_history_run_started",
        system="teamdraft",
        subsystem="history",
        draft_id=draft.pk,
        run_id=str(run.pk),
        origin=origin,
    )
    return run


def _round_facts(draft_round: DraftRound) -> dict[str, Any]:
    return {
        "round_id": draft_round.pk,
        "pick_number": draft_round.pick_number,
        "pick_phase": draft_round.pick_phase,
        "team_id": draft_round.drafting_team_id,
        "captain_id": draft_round.captain_id,
        "choice_id": draft_round.choice_id,
        "was_tie": draft_round.was_tie,
        "tie_roll_data": draft_round.tie_roll_data,
    }


def _superseded(
    run_id: UUID, kind: str, target: DraftRound | None, using: str
) -> UUID | None:
    if target is None:
        return None
    if kind == CheckpointKind.PICK_UNDONE:
        return target.committed_checkpoint_id
    if kind != CheckpointKind.PICK_COMMITTED:
        return None
    return (
        DraftCheckpoint.objects.using(using)
        .filter(run_id=run_id, round_id=target.pk, kind=CheckpointKind.PICK_COMMITTED)
        .order_by("-sequence")
        .values_list("pk", flat=True)
        .first()
    )


def capture_draft_checkpoint(
    draft: Draft,
    *,
    kind: str,
    round_id: int | None = None,
    previous_checkpoint_id: UUID | None = None,
    superseded_checkpoint_id: UUID | None = None,
    actor_id: int | None = None,
    transition: Mapping[str, Any] | None = None,
) -> DraftCheckpoint:
    """Append one checkpoint holding every team's current state and the round order."""
    using = _using(draft)
    if draft.tournament_id is None:
        raise ValueError("Draft history needs a tournament.")
    with transaction.atomic(using=using, savepoint=False), _owned_round_writes(using):
        locked = (
            Draft.objects.using(using)
            .nocache()
            .select_for_update()
            .filter(pk=draft.pk)
            .values("active_run_id", "history_sequence")
            .get()
        )
        run_id: UUID | None = locked["active_run_id"]
        sequence: int = locked["history_sequence"]
        if run_id is None:
            run_id = start_history_run(
                draft, origin=DraftRunOrigin.RESUMED_AT_ROLLOUT, actor_id=actor_id
            ).pk
            sequence = 0
        teams = list(
            Team.objects.using(using)
            .nocache()
            .select_for_update()
            .filter(tournament_id=draft.tournament_id)
            .order_by("pk")
        )
        states = ensure_current_team_states(teams, using=using)
        rounds = list(
            DraftRound.objects.using(using)
            .nocache()
            .filter(draft_id=draft.pk)
            .order_by("pick_number", "pk")
        )
        target = next((r for r in rounds if r.pk == round_id), None)
        if round_id is not None and target is None:
            raise ValueError("Checkpoint round does not belong to this draft.")
        if previous_checkpoint_id is None:
            previous_checkpoint_id = (
                DraftCheckpoint.objects.using(using)
                .filter(run_id=run_id)
                .order_by("-sequence")
                .values_list("pk", flat=True)
                .first()
            )
        if superseded_checkpoint_id is None:
            superseded_checkpoint_id = _superseded(run_id, kind, target, using)
        available_pool = capture_available_pool(
            tournament_id=draft.tournament_id,
            using=using,
            rounds=rounds,
            teams=teams,
            kind=kind,
            choice_id=target.choice_id if target else None,
            rating_context=pool_rating_context(
                states, tournament_id=draft.tournament_id, using=using
            ),
        )
        checkpoint = DraftCheckpoint.objects.using(using).create(
            run_id=run_id,
            sequence=sequence + 1,
            kind=kind,
            round_id=round_id,
            pick_number=target.pick_number if target else None,
            pick_phase=target.pick_phase if target else None,
            picker_id=target.captain_id if target else None,
            drafting_team_id=target.drafting_team_id if target else None,
            choice_id=target.choice_id if target else None,
            actor_id=actor_id,
            tie_facts=target.tie_roll_data if target and target.was_tie else None,
            context={
                "schema_version": CHECKPOINT_SCHEMA_VERSION,
                "draft_style": draft.draft_style,
                "team_states": {
                    str(team_id): str(state.pk) for team_id, state in states.items()
                },
                "rounds": [_round_facts(r) for r in rounds],
                "previous_checkpoint_id": (
                    str(previous_checkpoint_id) if previous_checkpoint_id else None
                ),
                "superseded_checkpoint_id": (
                    str(superseded_checkpoint_id) if superseded_checkpoint_id else None
                ),
                "transition": dict(transition or {}),
                "available_pool": available_pool,
            },
        )
        Draft.objects.using(using).filter(pk=draft.pk).update(
            history_sequence=sequence + 1
        )
        draft.history_sequence = sequence + 1
        draft.active_run_id = run_id
        if target is not None and kind in (
            CheckpointKind.PICK_COMMITTED,
            CheckpointKind.PICK_UNDONE,
        ):
            pointer = checkpoint if kind == CheckpointKind.PICK_COMMITTED else None
            DraftRound.objects.using(using).filter(pk=target.pk).update(
                committed_checkpoint=pointer
            )
            target.committed_checkpoint = pointer
            invalidate_after_commit(target)
        invalidate_after_commit(draft)
    log.info(
        "draft_checkpoint_captured",
        system="teamdraft",
        subsystem="history",
        draft_id=draft.pk,
        run_id=str(run_id),
        checkpoint_id=str(checkpoint.pk),
        sequence=checkpoint.sequence,
        kind=kind,
        round_id=round_id,
        team_count=len(states),
        pool_size=len(available_pool["players"]),
        pool_basis=available_pool["basis"],
    )
    return checkpoint


def commit_locked_pick(
    draft: Draft,
    draft_round: DraftRound,
    user: CustomUser,
    *,
    actor_id: int | None = None,
    settle: Callable[[], None] | None = None,
) -> DraftCheckpoint:
    """Pick on an already-locked round; ``settle`` runs the follow-up assignment
    and advancement before the checkpoint is captured."""
    with draft_action(_using(draft)):
        draft_round.draft = draft
        draft_round._apply_pick(user)
        if settle is not None:
            settle()
        checkpoint = capture_draft_checkpoint(
            draft,
            kind=CheckpointKind.PICK_COMMITTED,
            round_id=draft_round.pk,
            actor_id=actor_id,
        )
        draft_round.committed_checkpoint = checkpoint
        draft_round._remember_loaded()
        return checkpoint


def commit_draft_pick(
    round_id: int,
    user_id: int,
    *,
    actor_id: int | None = None,
    using: str = "default",
) -> DraftCheckpoint:
    with transaction.atomic(using=using):
        draft_id = (
            DraftRound.objects.using(using)
            .nocache()
            .filter(pk=round_id)
            .values_list("draft_id", flat=True)
            .get()
        )
        draft = (
            Draft.objects.using(using).nocache().select_for_update().get(pk=draft_id)
        )
        draft_round = (
            DraftRound.objects.using(using)
            .nocache()
            .select_for_update()
            .get(pk=round_id)
        )
        user = CustomUser.objects.using(using).get(pk=user_id)
        return commit_locked_pick(draft, draft_round, user, actor_id=actor_id)


def _lock_drafts(draft_ids: Sequence[int], using: str) -> list[Draft]:
    return list(
        Draft.objects.using(using)
        .nocache()
        .select_for_update()
        .filter(pk__in=sorted(set(draft_ids)))
        .order_by("pk")
    )


def repoint_draft_identity(
    drop_user_id: int, keep_user_id: int, *, using: str = "default"
) -> int:
    """Move live round captain/choice references from a merged-away account.

    Retained checkpoints keep their original scalar IDs; no pick is recorded.
    """
    if drop_user_id == keep_user_id:
        return 0
    refs = Q(captain_id=drop_user_id) | Q(choice_id=drop_user_id)
    with transaction.atomic(using=using, savepoint=False):
        draft_ids = list(
            DraftRound.objects.using(using)
            .nocache()
            .filter(refs)
            .values_list("draft_id", flat=True)
            .distinct()
        )
        if not draft_ids:
            return 0
        drafts = _lock_drafts(draft_ids, using)
        rows = list(
            DraftRound.objects.using(using)
            .nocache()
            .select_for_update()
            .filter(refs, draft_id__in=[d.pk for d in drafts])
            .order_by("pk")
        )
        with _owned_round_writes(using):
            for row in rows:
                fields = [
                    name
                    for name in ("captain", "choice")
                    if getattr(row, f"{name}_id") == drop_user_id
                ]
                for name in fields:
                    setattr(row, f"{name}_id", keep_user_id)
                row.save(update_fields=fields)
        invalidate_after_commit(*drafts)
    log.info(
        "draft_identity_repointed",
        system="teamdraft",
        subsystem="history",
        dropped_user_id=drop_user_id,
        kept_user_id=keep_user_id,
        round_count=len(rows),
        draft_ids=[d.pk for d in drafts],
    )
    return len(rows)


def follow_team_round_captain(
    team_id: int, old_user_id: int, new_user_id: int, *, using: str = "default"
) -> tuple[int, int]:
    """Move a team's rounds to its new captain; returns (total, picked) counts.

    The caller must have ruled out a captain shared with another team.
    """
    with transaction.atomic(using=using):
        team = Team.objects.using(using).nocache().get(pk=team_id)
        if (
            Team.objects.using(using)
            .nocache()
            .filter(
                tournament_id=team.tournament_id,
                captain_id__in=[old_user_id, new_user_id],
            )
            .exclude(pk=team_id)
            .exists()
        ):
            raise ValueError("Rounds of a shared captain cannot follow one team.")
        rounds = (
            DraftRound.objects.using(using)
            .nocache()
            .filter(draft__tournament_id=team.tournament_id, captain_id=old_user_id)
        )
        _lock_drafts(list(rounds.values_list("draft_id", flat=True)), using)
        updated = picked = 0
        with _owned_round_writes(using):
            for draft_round in rounds.select_for_update().order_by("pk"):
                draft_round.captain_id = new_user_id
                draft_round.save(update_fields=["captain"])
                updated += 1
                picked += draft_round.choice_id is not None
        return updated, picked


def import_uncaptured_rounds(
    draft: Draft, rows: Sequence[Mapping[str, Any]]
) -> list[DraftRound]:
    """Create imported rounds whose history is unavailable; no checkpoint is made."""
    using = _using(draft)
    with draft_action(using):
        return [
            DraftRound.objects.using(using).create(draft=draft, **row) for row in rows
        ]
