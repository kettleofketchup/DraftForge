"""Who is still draftable in a tournament, from ids alone.

Shared by ``Draft.users_remaining``, the prefetched live list and checkpoint
capture so every path applies the same exclusions. Never loads the
Tournament row.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db.models import QuerySet

from app.models import CustomUser
from draft.models.history import (
    AvailablePoolSnapshot,
    CheckpointKind,
    PoolBasis,
    PoolRatingContext,
)
from org.mmr import resolve_game_type
from org.models import OrgUserGameMmr
from tournament.models import Team, Tournament
from tournament.services.team_state_payload import owning_organization

if TYPE_CHECKING:
    # typing only: draft.models.team imports this module
    from draft.models.team import DraftRound
    from tournament.models import TeamState


def _tournament_users(tournament_id: int, *, using: str) -> QuerySet[CustomUser]:
    return (
        CustomUser.objects.using(using).nocache().filter(tournaments__pk=tournament_id)
    )


def locked_user_ids(tournament_id: int, *, using: str) -> QuerySet[CustomUser]:
    """Members of teams whose captain is missing or outside the tournament's users."""
    teams = Team.objects.using(using).nocache().filter(tournament_id=tournament_id)
    eligible = teams.filter(
        captain_id__in=_tournament_users(tournament_id, using=using).values("pk")
    )
    ineligible = teams.exclude(pk__in=eligible.values("pk"))
    return (
        CustomUser.objects.using(using)
        .nocache()
        .filter(teams_as_member__in=ineligible)
        .values("pk")
    )


def remaining_pool_queryset(
    tournament_id: int,
    *,
    using: str,
    picked_ids: Iterable[int],
    captain_ids: Iterable[int],
) -> QuerySet[CustomUser]:
    excluded = set(picked_ids) | set(captain_ids)
    return (
        _tournament_users(tournament_id, using=using)
        .exclude(id__in=excluded)
        .exclude(id__in=locked_user_ids(tournament_id, using=using))
        .exclude(teams_as_member__tournament_id=tournament_id)
        .exclude(teams_as_dropin__tournament_id=tournament_id)
        .exclude(teams_as_left__tournament_id=tournament_id)
        .distinct()
    )


def pool_rating_context(
    states: Mapping[int, "TeamState"], *, tournament_id: int, using: str
) -> PoolRatingContext:
    """The rating context the checkpoint's team states were recorded under."""
    contexts = [states[team_id].payload["rating_context"] for team_id in sorted(states)]
    if contexts:
        if any(context != contexts[0] for context in contexts[1:]):
            raise ValidationError("Checkpoint team states disagree on rating context.")
        first = contexts[0]
        return {
            "organization_id": first["organization_id"],
            "league_id": first["league_id"],
            "game_type": first["game_type"],
        }
    row = (
        Tournament.objects.using(using)
        .nocache()
        .filter(pk=tournament_id)
        .annotate(owner_id=owning_organization())
        .values("league_id", "owner_id", "game_type")
        .get()
    )
    return {
        "organization_id": row["owner_id"],
        "league_id": row["league_id"],
        "game_type": int(resolve_game_type(row["game_type"])),
    }


def capture_available_pool(
    *,
    tournament_id: int,
    using: str,
    rounds: Sequence["DraftRound"],
    teams: Sequence[Team],
    kind: str,
    choice_id: int | None,
    rating_context: PoolRatingContext,
) -> AvailablePoolSnapshot:
    """Frozen pool for one checkpoint; a pick records the pool it was chosen from."""
    ids = set(
        remaining_pool_queryset(
            tournament_id,
            using=using,
            picked_ids=[r.choice_id for r in rounds if r.choice_id is not None],
            captain_ids=[t.captain_id for t in teams if t.captain_id is not None],
        ).values_list("pk", flat=True)
    )
    before_pick = kind == CheckpointKind.PICK_COMMITTED
    if before_pick and choice_id is not None:
        ids.add(choice_id)
    org_id = rating_context["organization_id"]
    ratings: dict[int, int] = {}
    if org_id is not None and ids:
        ratings = dict(
            OrgUserGameMmr.objects.using(using)
            .nocache()
            .filter(
                org_user__organization_id=org_id,
                game_type=rating_context["game_type"],
                org_user__user_id__in=ids,
            )
            .values_list("org_user__user_id", "mmr")
        )
    return {
        "basis": (
            PoolBasis.BEFORE_PICK.value
            if before_pick
            else PoolBasis.AT_CHECKPOINT.value
        ),
        "rating_context": dict(rating_context),
        "players": [
            {"user_id": pk, "draft_mmr": ratings.get(pk, 0)} for pk in sorted(ids)
        ],
    }
