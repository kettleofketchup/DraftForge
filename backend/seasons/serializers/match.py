from datetime import datetime
from typing import Any

from django.db.models import Prefetch, QuerySet
from django.utils import timezone
from rest_framework import serializers

from seasons.models import RescheduleProposal, Season, SeasonMatch, SeasonTeam
from seasons.models.choices import MatchStatus, ProposalStatus
from seasons.permissions import MatchViewer
from seasons.services.guards import match_ready_error
from seasons.services.reschedule import can_propose, can_respond, can_withdraw
from seasons.services.results import report_denial, respond_denial, staff_denial


def with_match_details(matches: QuerySet[SeasonMatch]) -> QuerySet[SeasonMatch]:
    return matches.select_related("team_a", "team_b").prefetch_related(
        "games",
        Prefetch(
            "reschedule_proposals",
            queryset=RescheduleProposal.objects.filter(status=ProposalStatus.PENDING),
            to_attr="pending_proposals",
        ),
    )


def team_slim(team: SeasonTeam | None) -> dict[str, Any] | None:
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
    reported_by_team_id = serializers.SerializerMethodField()
    report_response = serializers.SerializerMethodField()
    report_dispute_reason = serializers.SerializerMethodField()
    viewer = serializers.SerializerMethodField()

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
            "reported_by_team_id",
            "report_response",
            "report_dispute_reason",
            "viewer",
        )
        read_only_fields = fields

    @property
    def match_viewer(self) -> MatchViewer:
        return self.context["viewer"]

    @property
    def season(self) -> Season:
        return self.context["season"]

    @property
    def now(self) -> datetime:
        if "now" not in self.context:
            self.context["now"] = timezone.now()
        return self.context["now"]

    def _party_or_staff(self, match: SeasonMatch) -> bool:
        viewer = self.match_viewer
        return viewer.staff or viewer.admin or viewer.is_party_captain(match)

    def get_reported_by_team_id(self, match: SeasonMatch) -> int | None:
        return match.reported_by_team_id if self._party_or_staff(match) else None

    def get_report_response(self, match: SeasonMatch) -> str | None:
        return match.report_response if self._party_or_staff(match) else None

    def get_report_dispute_reason(self, match: SeasonMatch) -> str | None:
        return match.report_dispute_reason if self._party_or_staff(match) else None

    def get_viewer(self, match: SeasonMatch) -> dict[str, bool]:
        viewer, season = self.match_viewer, self.season
        return {
            "can_staff": staff_denial(viewer, match) is None
            and match_ready_error(match) is None,
            "can_report": report_denial(viewer, match, season, self.now) is None,
            "can_respond": respond_denial(viewer, match, season) is None,
            "can_propose_reschedule": can_propose(viewer, match, season, self.now),
            "can_respond_reschedule": can_respond(viewer, match, season, self.now),
            "can_withdraw_reschedule": can_withdraw(viewer, match, season),
        }

    def get_team_a(self, match: SeasonMatch) -> dict[str, Any] | None:
        return team_slim(match.team_a)

    def get_team_b(self, match: SeasonMatch) -> dict[str, Any] | None:
        return team_slim(match.team_b)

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
        if not self._party_or_staff(match):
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


class RescheduleProposalSerializer(serializers.ModelSerializer):
    match_id = serializers.IntegerField(read_only=True)
    proposed_by_team_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = RescheduleProposal
        fields = (
            "pk",
            "match_id",
            "proposed_at",
            "proposed_by_team_id",
            "status",
            "created_at",
            "responded_at",
        )
        read_only_fields = fields
