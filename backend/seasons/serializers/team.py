from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from django.db.models import Prefetch, QuerySet
from rest_framework import serializers

from league.permissions import can_view_league_members
from org.permissions import can_view_org_members
from seasons.models import Season, SeasonTeam, SeasonTeamMember
from seasons.models.choices import MemberRole
from seasons.permissions import AnyUser, can_staff
from seasons.selectors import shown_roster_reason
from seasons.serializers.users import UserSlimSerializer
from seasons.services.mmr_caps import (
    EffectiveCaps,
    RosterEntry,
    RosterMmr,
    division_caps,
    roster_mmr,
    season_default_caps,
)
from seasons.services.registration import member_mmrs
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
    default_caps: EffectiveCaps = field(
        default_factory=lambda: EffectiveCaps(team_total=None, player_max=None)
    )
    division_caps: dict[int, EffectiveCaps] = field(default_factory=dict)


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
    divisions = list(season.divisions.all())
    viewer.default_caps = season_default_caps(season, divisions)
    viewer.division_caps = division_caps(season, divisions)
    return viewer


class SeasonTeamSerializer(serializers.ModelSerializer):
    division_id = serializers.IntegerField(read_only=True, allow_null=True)
    status_reason = serializers.SerializerMethodField()
    captain = UserSlimSerializer(read_only=True, allow_null=True)
    members = serializers.SerializerMethodField()
    team_mmr_total_cap = serializers.SerializerMethodField()
    player_mmr_cap = serializers.SerializerMethodField()
    total_mmr = serializers.SerializerMethodField()
    average_mmr = serializers.SerializerMethodField()
    max_member_mmr = serializers.SerializerMethodField()
    mmr_unknown_count = serializers.SerializerMethodField()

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
            "team_mmr_total_cap",
            "player_mmr_cap",
            "total_mmr",
            "average_mmr",
            "max_member_mmr",
            "mmr_unknown_count",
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

    def _caps(self, team: SeasonTeam) -> EffectiveCaps:
        if team.division_id is None:
            return self.viewer.default_caps
        return self.viewer.division_caps.get(team.division_id, self.viewer.default_caps)

    def _active_entries(self, team: SeasonTeam) -> list[RosterEntry]:
        return [
            RosterEntry(user_id=m.user_id, role=m.role)
            for m in shown_rows(team)
            if m.active and m.user_id is not None
        ]

    def _sees_mmr(self, user_id: int) -> bool:
        viewer = self.viewer
        return viewer.staff or (
            viewer.sees_league and user_id in viewer.league_member_ids
        )

    def _summary(self, team: SeasonTeam, *, players_only: bool) -> RosterMmr | None:
        entries = self._active_entries(team)
        if not entries:
            return None
        inputs = [e for e in entries if not players_only or e.role == MemberRole.PLAYER]
        if not all(self._sees_mmr(e.user_id) for e in inputs):
            return None
        return roster_mmr(entries, self.viewer.mmrs)

    def get_team_mmr_total_cap(self, team: SeasonTeam) -> int | None:
        return self._caps(team).team_total

    def get_player_mmr_cap(self, team: SeasonTeam) -> int | None:
        return self._caps(team).player_max

    def get_total_mmr(self, team: SeasonTeam) -> int | None:
        summary = self._summary(team, players_only=True)
        return summary.total if summary else None

    def get_average_mmr(self, team: SeasonTeam) -> int | None:
        summary = self._summary(team, players_only=True)
        return summary.average if summary else None

    def get_max_member_mmr(self, team: SeasonTeam) -> int | None:
        summary = self._summary(team, players_only=False)
        return summary.max_member_mmr if summary else None

    def get_mmr_unknown_count(self, team: SeasonTeam) -> int | None:
        if not self.viewer.staff:
            return None
        summary = self._summary(team, players_only=False)
        return len(summary.unknown_user_ids) if summary else None
