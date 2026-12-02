"""Team-draft timeout actions."""

from collections.abc import Callable

from django.utils import timezone

from draft.models import CheckpointKind, Draft, DraftRound, TimeoutAction
from draft.services.shuffle import reassign_round_captain
from draft.services.team import (
    activate_round,
    emit_event,
    team_for_round,
    team_payload,
)
from draft.services.team_history import capture_draft_checkpoint, draft_action
from telemetry.logging import get_logger
from tournament.models import Team

log = get_logger(__name__)

TimeoutActionFn = Callable[[Draft, DraftRound], DraftRound | None]


def recompute_pick_phase(pick_number: int, num_teams: int) -> int:
    return (pick_number - 1) // num_teams + 1


def find_swap_target(draft: Draft, round: DraftRound) -> DraftRound | None:
    return (
        draft.draft_rounds.select_for_update()
        .nocache()
        .filter(choice__isnull=True, pick_number__gt=round.pick_number)
        .exclude(captain_id=round.captain_id)
        .order_by("pick_number")
        .first()
    )


def _unavailable(draft: Draft, round: DraftRound, team: Team | None) -> None:
    emit_event(
        draft,
        "pick_skip_unavailable",
        {"pick_number": round.pick_number, **team_payload(team)},
    )
    log.info(
        "timeout_skip_unavailable",
        system="teamdraft",
        subsystem="timer",
        draft_id=draft.pk,
        pick_number=round.pick_number,
    )


def _record_skip(
    draft: Draft,
    round: DraftRound,
    skipped: Team | None,
    *,
    from_pick_number: int,
    next_round: DraftRound,
) -> None:
    capture_draft_checkpoint(
        draft,
        kind=CheckpointKind.PICK_SKIPPED,
        round_id=round.pk,
        transition={
            "skipped_team_id": skipped.pk if skipped else None,
            "skipped_captain_id": skipped.captain_id if skipped else None,
            "from_pick_number": from_pick_number,
            "deferred_to_pick_number": round.pick_number,
            "next_round_id": next_round.pk,
            "next_team_id": next_round.drafting_team_id,
        },
    )


def skip_turn(draft: Draft, round: DraftRound) -> DraftRound | None:
    with draft_action(draft._state.db or "default"):
        return _skip_turn(draft, round)


def _skip_turn(draft: Draft, round: DraftRound) -> DraftRound | None:
    team = team_for_round(draft, round)
    options = draft.tournament.get_draft_options(fresh=True)
    skipped: dict[str, int] = {
        "pick_duration_ms": round.pick_duration_ms or 0,
        "reserve_used_ms": round.reserve_used_ms or 0,
    }
    old_number = round.pick_number

    if draft.draft_style == "shuffle":
        if team is None:
            _unavailable(draft, round, team)
            return None
        now = timezone.now()
        tie_data = reassign_round_captain(
            draft, round, {team.pk}, reason="timeout_skip", now=now
        )
        if round.captain_id == team.captain_id:
            _unavailable(draft, round, team)
            return None
        round.skip_count += 1
        round.pick_duration_ms = 0
        round.reserve_used_ms = 0
        round.timed_out_at = None
        round.save(
            update_fields=[
                "skip_count",
                "pick_duration_ms",
                "reserve_used_ms",
                "timed_out_at",
            ]
        )
        emit_event(
            draft,
            "pick_skipped",
            {
                "pick_number": old_number,
                **team_payload(team, "skipped"),
                **team_payload(team_for_round(draft, round), "next"),
                "from_pick_number": old_number,
                "to_pick_number": old_number,
                "deferred_to_pick_number": None,
                **skipped,
            },
        )
        activate_round(
            draft,
            round,
            options,
            now=now,
            armed=True,
            hold_ms=tie_data["hold_ms"] if tie_data else 0,
        )
        _record_skip(draft, round, team, from_pick_number=old_number, next_round=round)
        log.info(
            "timeout_skip",
            system="teamdraft",
            subsystem="timer",
            draft_id=draft.pk,
            pick_number=old_number,
            style="shuffle",
        )
        return round

    target = find_swap_target(draft, round)
    if target is None:
        _unavailable(draft, round, team)
        return None
    num_teams = draft.teams.count()
    round.pick_number, target.pick_number = target.pick_number, round.pick_number
    round.pick_phase = recompute_pick_phase(round.pick_number, num_teams)
    target.pick_phase = recompute_pick_phase(target.pick_number, num_teams)
    round.skip_count += 1
    round.started_at = round.timed_out_at = None
    round.save()
    target.save()
    emit_event(
        draft,
        "pick_skipped",
        {
            "pick_number": round.pick_number,
            **team_payload(team, "skipped"),
            **team_payload(team_for_round(draft, target), "next"),
            "from_pick_number": old_number,
            "to_pick_number": target.pick_number,
            "deferred_to_pick_number": round.pick_number,
            **skipped,
        },
    )
    activate_round(draft, target, options, now=timezone.now(), armed=True)
    _record_skip(draft, round, team, from_pick_number=old_number, next_round=target)
    log.info(
        "timeout_skip",
        system="teamdraft",
        subsystem="timer",
        draft_id=draft.pk,
        from_pick_number=old_number,
        deferred_to_pick_number=round.pick_number,
        style="snake",
    )
    return target


TIMEOUT_ACTIONS: dict[str, TimeoutActionFn] = {TimeoutAction.SKIP_TURN.value: skip_turn}
