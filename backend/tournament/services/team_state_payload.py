from collections.abc import Sequence
from typing import NamedTuple

from django.db.models import Case, F, IntegerField, OuterRef, Subquery, When

from org.mmr import game_for_tournament
from org.models import OrgUserGameMmr
from tournament.models.team import Team
from tournament.models.tournament import Tournament
from tournament.state_types import TeamStatePayload


class ScopedPayload(NamedTuple):
    organization_id: int | None
    payload: TeamStatePayload


def owning_organization(tournament: str = "") -> Case:
    prefix = f"{tournament}__" if tournament else ""
    latest_event = (
        Tournament.objects.filter(
            pk=OuterRef(f"{prefix}pk"), source_event__isnull=False
        )
        .order_by("-source_event__scheduled_at", "source_event__pk")
        .values("source_event__organization_id")[:1]
    )
    return Case(
        When(
            **{f"{prefix}league__organization__isnull": False},
            then=F(f"{prefix}league__organization_id"),
        ),
        When(
            **{f"{prefix}organization__isnull": False},
            then=F(f"{prefix}organization_id"),
        ),
        default=Subquery(latest_event),
        output_field=IntegerField(),
    )


def capture_team_payloads(
    teams: Sequence[Team], *, using: str
) -> dict[int, TeamStatePayload]:
    return {
        pk: scoped.payload
        for pk, scoped in capture_scoped_payloads(teams, using=using).items()
    }


def capture_scoped_payloads(
    teams: Sequence[Team], *, using: str
) -> dict[int, ScopedPayload]:
    team_ids = sorted({team.pk for team in teams})
    if not team_ids:
        return {}
    persisted = list(
        Team.objects.using(using)
        .nocache()
        .filter(pk__in=team_ids)
        .select_related("tournament__league")
        .annotate(owning_organization_id=owning_organization("tournament"))
    )
    rosters: dict[str, dict[int, set[int]]] = {}
    for field in ("members", "dropin_members", "left_members", "league_users"):
        relation = Team._meta.get_field(field)
        target = relation.m2m_reverse_field_name()
        rows = (
            relation.remote_field.through.objects.using(using)
            .nocache()
            .filter(team_id__in=team_ids)
            .values_list("team_id", f"{target}_id")
        )
        mapping: dict[int, set[int]] = {}
        for team_id, person_id in rows:
            mapping.setdefault(team_id, set()).add(person_id)
        rosters[field] = mapping
    contexts: dict[int, tuple[int | None, int | None, int]] = {}
    wanted_orgs: set[int] = set()
    wanted_users: set[int] = set()
    for team in persisted:
        tournament = team.tournament
        league = tournament.league if tournament else None
        org_id = team.owning_organization_id
        contexts[team.pk] = (
            org_id,
            league.pk if league else None,
            int(game_for_tournament(tournament)),
        )
        if org_id is not None:
            wanted_orgs.add(org_id)
        wanted_users.update(rosters["members"].get(team.pk, set()))
        if team.captain_id is not None:
            wanted_users.add(team.captain_id)
    ratings = {
        (org_id, game, user_id): mmr
        for org_id, game, user_id, mmr in OrgUserGameMmr.objects.using(using)
        .nocache()
        .filter(
            org_user__organization_id__in=wanted_orgs,
            org_user__user_id__in=wanted_users,
        )
        .values_list(
            "org_user__organization_id", "game_type", "org_user__user_id", "mmr"
        )
    }
    result: dict[int, ScopedPayload] = {}
    for team in persisted:
        org_id, league_id, game = contexts[team.pk]
        members = sorted(rosters["members"].get(team.pk, set()))
        rated = set(members)
        if team.captain_id is not None:
            rated.add(team.captain_id)
        mmrs = {str(pk): ratings.get((org_id, game, pk), 0) for pk in sorted(rated)}
        payload: TeamStatePayload = {
            "name": team.name,
            "captain_id": team.captain_id,
            "deputy_captain_id": team.deputy_captain_id,
            "member_ids": members,
            "dropin_ids": sorted(rosters["dropin_members"].get(team.pk, set())),
            "left_ids": sorted(rosters["left_members"].get(team.pk, set())),
            "league_user_ids": sorted(rosters["league_users"].get(team.pk, set())),
            "draft_order": team.draft_order,
            "points": team.current_points,
            "placement": team.placement,
            "rating_context": {
                "organization_id": org_id,
                "league_id": league_id,
                "game_type": game,
            },
            "draft_mmr_by_user_id": mmrs,
            "total_draft_mmr": sum(mmrs.values()),
        }
        result[team.pk] = ScopedPayload(team.owning_organization_id, payload)
    return result
