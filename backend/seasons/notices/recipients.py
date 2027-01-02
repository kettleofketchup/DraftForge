from org.discord_sync.access import is_departed_org_member
from org.models import OrgUser
from seasons.models import SeasonTeam, SeasonTeamMember
from seasons.models.choices import TeamStatus
from seasons.notices.facts import Situation
from seasons.notices.schemas import RecipientsLiteral
from seasons.permissions import is_captain


def _roster_ids(teams: list[SeasonTeam], org_id: int | None) -> list[int]:
    user_ids = list(
        SeasonTeamMember.objects.filter(
            team__in=teams, active=True, user__isnull=False
        ).values_list("user_id", flat=True)
    )
    if org_id is None:
        return user_ids
    departed = set(
        OrgUser.objects.nocache()
        .filter(organization_id=org_id, user_id__in=user_ids, is_active=False)
        .values_list("user_id", flat=True)
    )
    return [user_id for user_id in user_ids if user_id not in departed]


def _both_teams_ids(
    teams: list[SeasonTeam], recipients: RecipientsLiteral | None, org_id: int | None
) -> list[int]:
    if recipients == "roster":
        return _roster_ids(teams, org_id)
    return [
        team.captain.pk
        for team in teams
        if team.captain is not None and is_captain(team.captain, team)
    ]


def recipient_ids(
    situation: Situation,
    actor_id: int | None,
    recipients: RecipientsLiteral | None = None,
) -> list[int]:
    """Who to DM now; never the person who caused the notice.

    ``recipients`` applies only to messages about both teams of a match.
    """
    team = situation.team
    if team is None:
        return []
    org_id = situation.season.league.organization_id
    if situation.other_team is not None:
        user_ids = _both_teams_ids([team, situation.other_team], recipients, org_id)
        return [user_id for user_id in user_ids if user_id != actor_id]
    if situation.member is not None:
        player = situation.member.user
        if player is None or player.pk == actor_id:
            return []
        return [] if is_departed_org_member(player, org_id) else [player.pk]
    captain = team.captain
    if captain is None or captain.pk == actor_id:
        return []
    # is_captain is False for every captain of a rejected team.
    if team.status == TeamStatus.REJECTED:
        return [] if is_departed_org_member(captain, org_id) else [captain.pk]
    return [captain.pk] if is_captain(captain, team) else []
