"""Display-safe game lineup revision envelopes and pinned game summaries."""

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db.models import QuerySet

from tournament.models import Game, GameLineupRevision, TeamState
from tournament.serializers.team_state import (
    hydrate_people,
    state_envelope,
    state_person_ids,
)
from tournament.services.recorded_scope import recorded_scope_reader
from tournament.state_types import RecordedScope

Reader = Callable[[RecordedScope], bool]

LINEUP_READER = "lineup_reader"
GAME_LINEUP_RELATIONS: tuple[str, ...] = (
    "active_lineup__radiant_state",
    "active_lineup__dire_state",
)
SIDES: tuple[str, str] = ("radiant", "dire")


def _timestamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def revision_queryset() -> QuerySet[GameLineupRevision]:
    return GameLineupRevision.objects.select_related(
        "previous", "radiant_state", "dire_state"
    )


def _readable_states(revision: GameLineupRevision, can_read: Reader) -> set[str]:
    return {
        str(state.pk)
        for state in (revision.radiant_state, revision.dire_state)
        if can_read(state.scope)
    }


def revision_envelope(
    revision: GameLineupRevision,
    *,
    can_read: Reader,
    can_manage: Reader,
) -> dict[str, Any]:
    readable = _readable_states(revision, can_read)
    previous = revision.previous
    previous_readable = previous is not None and can_read(previous.scope)
    envelope: dict[str, Any] = {
        "id": str(revision.pk),
        "game_id": revision.game_identity_id,
        "version": revision.version,
        "kind": revision.kind,
        "recorded_at": _timestamp(revision.recorded_at),
        "scope": {
            "organization_id": revision.organization_id,
            "league_id": revision.league_id,
            "tournament_id": revision.tournament_id,
        },
        "previous_revision_id": str(previous.pk) if previous_readable else None,
        "previous_revision_unavailable": previous is not None and not previous_readable,
    }
    for side in SIDES:
        state_id = str(getattr(revision, f"{side}_state_id"))
        envelope[f"{side}_team_identity_id"] = getattr(
            revision, f"{side}_team_identity_id"
        )
        envelope[f"{side}_state_id"] = state_id if state_id in readable else None
    if can_manage(revision.scope):
        envelope["actor_id"] = revision.actor_id
        envelope["reason"] = revision.reason
    return envelope


def serialize_revisions(
    revisions: Sequence[GameLineupRevision],
    *,
    can_read: Reader,
    can_manage: Reader,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Revision envelopes plus the readable states and people they reference,
    including the actor of each revision the viewer may manage."""
    states: dict[str, TeamState] = {}
    actor_ids: set[int] = set()
    for revision in revisions:
        for state in (revision.radiant_state, revision.dire_state):
            if can_read(state.scope):
                states[str(state.pk)] = state
        if revision.actor_id is not None and can_manage(revision.scope):
            actor_ids.add(revision.actor_id)
    ordered = [states[key] for key in sorted(states)]
    return (
        [
            revision_envelope(revision, can_read=can_read, can_manage=can_manage)
            for revision in revisions
        ],
        {str(state.pk): state_envelope(state) for state in ordered},
        hydrate_people(state_person_ids(ordered) | actor_ids),
    )


def lineup_reader(context: dict[str, Any]) -> Reader:
    """Public-display reader shared by one serialization.

    Game, bracket, league-match and hero draft payloads are cached and
    broadcast to everyone, so their pinned sides follow the public display
    policy, never the requesting user's archival access.
    """
    reader = context.get(LINEUP_READER)
    if reader is None:
        reader = recorded_scope_reader(AnonymousUser())
        context[LINEUP_READER] = reader
    return reader


def _side(state: TeamState) -> dict[str, Any]:
    return {
        "state_id": str(state.pk),
        "team_identity_id": state.team_identity_id,
        "name": state.payload["name"],
        "captain_id": state.payload["captain_id"],
    }


def lineup_summary(game: Game, can_read: Reader) -> dict[str, Any]:
    """The game's lineup status and its pinned display sides when readable."""
    summary: dict[str, Any] = {
        "status": game.historical_lineup_status,
        "version": game.lineup_version,
        "active_revision_id": None,
        "kind": None,
        "recorded_at": None,
        "available": False,
        "radiant": None,
        "dire": None,
        "winner_side": None,
    }
    if game.active_lineup_id is None:
        return summary
    revision = game.active_lineup
    if not can_read(revision.scope):
        return summary
    summary.update(
        active_revision_id=str(revision.pk),
        kind=revision.kind,
        recorded_at=_timestamp(revision.recorded_at),
        available=True,
    )
    for side in SIDES:
        state = getattr(revision, f"{side}_state")
        if can_read(state.scope):
            summary[side] = _side(state)
        if game.winning_team_identity_id == getattr(
            revision, f"{side}_team_identity_id"
        ):
            summary["winner_side"] = side
    return summary


def live_team_ids(game: Game) -> dict[str, int | None]:
    return {
        "radiant": game.radiant_team_id,
        "dire": game.dire_team_id,
        "winning": game.winning_team_id,
    }
