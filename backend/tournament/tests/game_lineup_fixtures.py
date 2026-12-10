from django.utils import timezone

from app.models import CustomUser
from common.game import GameType
from league.models import League
from org.models import Organization, OrgUser, OrgUserGameMmr
from tournament.models import Game, Team, TeamState, Tournament


def latest_state(team_id: int) -> TeamState:
    state = (
        TeamState.objects.filter(team_identity_id=team_id).order_by("-revision").first()
    )
    assert state is not None
    return state


class LineupFixture:
    def __init__(self, prefix: str) -> None:
        self.org = Organization.objects.create(name=f"{prefix} org")
        self.league = League.objects.create(
            name=f"{prefix} league", organization=self.org
        )
        self.tournament = Tournament.objects.create(
            name=f"{prefix} cup", league=self.league, date_played=timezone.now()
        )
        self.staff = CustomUser.objects.create_superuser(
            username=f"{prefix}-staff", password="x", email=f"{prefix}@example.com"
        )
        self.teams: list[Team] = []
        self.members: list[CustomUser] = []
        for index in range(3):
            captain = CustomUser.objects.create_user(username=f"{prefix}-cap{index}")
            member = CustomUser.objects.create_user(username=f"{prefix}-mem{index}")
            org_user = OrgUser.objects.create(user=member, organization=self.org)
            OrgUserGameMmr.objects.create(
                org_user=org_user, game_type=GameType.DOTA2, mmr=3000 + index
            )
            team = Team.objects.create(
                name=f"{prefix} team {index}",
                tournament=self.tournament,
                captain=captain,
            )
            team.members.add(captain, member)
            self.teams.append(team)
            self.members.append(member)

    def game(self, *, status: str = "pending", **fields: object) -> Game:
        values: dict[str, object] = {
            "tournament": self.tournament,
            "radiant_team": self.teams[0],
            "dire_team": self.teams[1],
            "status": status,
        }
        values.update(fields)
        return Game.objects.create(**values)
