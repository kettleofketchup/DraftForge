from org.discord_sync.access import is_departed_org_member
from seasons.models.choices import TeamStatus
from seasons.notices.facts import Situation
from seasons.permissions import is_captain


def recipient_ids(situation: Situation, actor_id: int | None) -> list[int]:
    """Who to DM now; never the person who caused the notice."""
    team = situation.team
    org_id = situation.season.league.organization_id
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
