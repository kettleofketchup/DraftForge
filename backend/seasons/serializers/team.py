from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from django.db.models import Prefetch, QuerySet
from rest_framework import serializers

from league.permissions import can_view_league_members
from org.permissions import can_view_org_members
from seasons.models import Season, SeasonTeam, SeasonTeamMember
from seasons.permissions import AnyUser, can_staff
from seasons.selectors import shown_roster_reason
from seasons.serializers.users import UserSlimSerializer
from seasons.services.registration import average_of, member_mmrs
from user.querysets import with_user_profiles


@dataclass
class TeamViewer:
    user_id: int | None
    staff: bool
    sees_org: bool
    sees_league: bool
    private: bool
    league_member_ids: set[int] = field(default_factory=set)
    mmrs: dict[int, int] = field(default_factory=dict)
    default_cap: int | None = None


def with_team_rosters(teams: QuerySet[SeasonTeam]) -> QuerySet[SeasonTeam]:
    members = with_user_profiles(
        SeasonTeamMember.objects.order_by("added_at", "pk"), "user", dota=True
    )
    return (
        with_user_profiles(teams, "captain", dota=True)
        .select_related("division")
        .prefetch_related(Prefetch("members", queryset=members))
    )


def shown_rows(team: SeasonTeam) -> list[SeasonTeamMember]:
    reason = shown_roster_reason(team)
    rows = list(team.members.all())
    if reason is None:
        return [m for m in rows if m.active]
    return [m for m in rows if not m.active and m.left_reason == reason]


def build_viewer(
    user: AnyUser, season: Season, teams: Iterable[SeasonTeam]
) -> TeamViewer:
    league = season.league
    org = league.organization
    authenticated = bool(user and user.is_authenticated)
    staff = can_staff(user, league)
    viewer = TeamViewer(
        user_id=user.pk if authenticated else None,
        staff=staff,
        sees_org=staff
        or (org is not None and can_view_org_members(user, league.organization_id)),
        sees_league=can_view_league_members(user, league),
        private=bool(org and org.members_private),
    )
    user_ids = {
        m.user_id for team in teams for m in shown_rows(team) if m.user_id is not None
    }
    if staff or viewer.sees_league:
        viewer.mmrs, viewer.league_member_ids = member_mmrs(
            league, user_ids, seeded=staff
        )
    if staff:
        default = next((d for d in season.divisions.all() if d.is_default), None)
        viewer.default_cap = (
            default.mmr_cap
            if default is not None and default.mmr_cap is not None
            else season.mmr_cap
        )
    return viewer


class SeasonTeamSerializer(serializers.ModelSerializer):
    division_id = serializers.IntegerField(read_only=True, allow_null=True)
    status_reason = serializers.SerializerMethodField()
    captain = UserSlimSerializer(read_only=True, allow_null=True)
    members = serializers.SerializerMethodField()
    average_mmr = serializers.SerializerMethodField()
    effective_mmr_cap = serializers.SerializerMethodField()

    class Meta:
        model = SeasonTeam
        fields = (
            "pk",
            "name",
            "status",
            "status_reason",
            "division_id",
            "seed",
            "captain",
            "members",
            "average_mmr",
            "effective_mmr_cap",
            "registered_at",
        )
        read_only_fields = fields

    @property
    def viewer(self) -> TeamViewer:
        return self.context["viewer"]

    def _insider(self, team: SeasonTeam) -> bool:
        uid = self.viewer.user_id
        if uid is None:
            return False
        return uid == team.captain_id or any(m.user_id == uid for m in shown_rows(team))

    def get_status_reason(self, team: SeasonTeam) -> str:
        if self.viewer.staff or self._insider(team):
            return team.status_reason
        return ""

    def get_members(self, team: SeasonTeam) -> list[dict[str, Any]] | None:
        viewer = self.viewer
        rows = shown_rows(team)
        if not (viewer.sees_org or self._insider(team)):
            if viewer.sees_league:
                rows = [m for m in rows if m.user_id in viewer.league_member_ids]
            elif viewer.private:
                return None
        return [self._member(m) for m in rows]

    def _member(self, member: SeasonTeamMember) -> dict[str, Any]:
        viewer = self.viewer
        uid = member.user_id
        league_mmr: int | None = None
        if uid is not None and (
            viewer.staff or (viewer.sees_league and uid in viewer.league_member_ids)
        ):
            league_mmr = viewer.mmrs.get(uid)
        return {
            "user": UserSlimSerializer(member.user).data if member.user else None,
            "role": member.role,
            "league_mmr": league_mmr,
            "is_league_member": uid in viewer.league_member_ids
            if viewer.staff
            else None,
        }

    def get_average_mmr(self, team: SeasonTeam) -> int | None:
        if not self.viewer.staff:
            return None
        ids = [m.user_id for m in shown_rows(team) if m.user_id is not None]
        return average_of(ids, self.viewer.mmrs)

    def get_effective_mmr_cap(self, team: SeasonTeam) -> int | None:
        if not self.viewer.staff:
            return None
        if team.division is not None and team.division.mmr_cap is not None:
            return team.division.mmr_cap
        if team.division is not None:
            return team.season.mmr_cap
        return self.viewer.default_cap
