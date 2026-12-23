from dataclasses import dataclass, field
from typing import Any

from django.db.models import Prefetch, QuerySet
from rest_framework import serializers

from seasons.models import RescheduleProposal, Season, SeasonMatch, SeasonTeam
from seasons.models.choices import MatchStatus, ProposalStatus
from seasons.permissions import AnyUser, can_staff, is_captain
from seasons.selectors import ACTIVE_TEAM_STATUSES


@dataclass(frozen=True)
class MatchViewer:
    staff: bool
    captain_team_ids: frozenset[int] = field(default_factory=frozenset)


def build_match_viewer(user: AnyUser, season: Season) -> MatchViewer:
    staff = can_staff(user, season.league)
    if not user or not user.is_authenticated:
        return MatchViewer(staff=staff)
    teams = SeasonTeam.objects.filter(
        season=season, captain_id=user.pk, status__in=ACTIVE_TEAM_STATUSES
    )
    captained: set[int] = set()
    for team in teams:
        team.season = season
        if is_captain(user, team):
            captained.add(team.pk)
    return MatchViewer(staff=staff, captain_team_ids=frozenset(captained))


def with_match_details(matches: QuerySet[SeasonMatch]) -> QuerySet[SeasonMatch]:
    return matches.select_related("team_a", "team_b").prefetch_related(
        "games",
        Prefetch(
            "reschedule_proposals",
            queryset=RescheduleProposal.objects.filter(status=ProposalStatus.PENDING),
            to_attr="pending_proposals",
        ),
    )


def _team(team: SeasonTeam | None) -> dict[str, Any] | None:
    if team is None:
        return None
    return {"pk": team.pk, "name": team.name, "status": team.status}


class SeasonMatchSerializer(serializers.ModelSerializer):
    division_id = serializers.IntegerField(read_only=True)
    team_a = serializers.SerializerMethodField()
    team_b = serializers.SerializerMethodField()
    winner_id = serializers.IntegerField(read_only=True, allow_null=True)
    forfeit_by_id = serializers.IntegerField(read_only=True, allow_null=True)
    games = serializers.SerializerMethodField()
    reported_games = serializers.SerializerMethodField()
    pending_reschedule = serializers.SerializerMethodField()

    class Meta:
        model = SeasonMatch
        fields = (
            "pk",
            "stage",
            "round",
            "position",
            "division_id",
            "best_of",
            "team_a",
            "team_b",
            "scheduled_at",
            "default_slot_at",
            "status",
            "team_a_wins",
            "team_b_wins",
            "winner_id",
            "forfeit_by_id",
            "double_forfeit",
            "games",
            "reported_games",
            "pending_reschedule",
        )
        read_only_fields = fields

    @property
    def viewer(self) -> MatchViewer:
        return self.context["viewer"]

    def get_team_a(self, match: SeasonMatch) -> dict[str, Any] | None:
        return _team(match.team_a)

    def get_team_b(self, match: SeasonMatch) -> dict[str, Any] | None:
        return _team(match.team_b)

    def get_games(self, match: SeasonMatch) -> list[dict[str, Any]]:
        return [
            {
                "number": game.number,
                "winner_id": game.winner_id,
                "steam_match_id": game.steam_match_id,
            }
            for game in match.games.all()
        ]

    def get_reported_games(self, match: SeasonMatch) -> list[dict[str, Any]] | None:
        if match.status != MatchStatus.REPORTED or match.reported_games is None:
            return None
        return [
            {
                "winner_team_id": game["winner_team_id"],
                "steam_match_id": game.get("steam_match_id"),
            }
            for game in match.reported_games
        ]

    def get_pending_reschedule(self, match: SeasonMatch) -> dict[str, Any] | None:
        viewer = self.viewer
        party = {match.team_a_id, match.team_b_id} & viewer.captain_team_ids
        if not (viewer.staff or party):
            return None
        proposals = getattr(match, "pending_proposals", None)
        if proposals is None:
            proposals = list(
                match.reschedule_proposals.filter(status=ProposalStatus.PENDING)
            )
        if not proposals:
            return None
        proposal = proposals[0]
        return {
            "pk": proposal.pk,
            "proposed_at": serializers.DateTimeField().to_representation(
                proposal.proposed_at
            ),
            "proposed_by_team_id": proposal.proposed_by_team_id,
        }
