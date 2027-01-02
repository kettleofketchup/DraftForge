from datetime import timedelta

from seasons.models import RescheduleProposal, SeasonNotice, SeasonTeamMember
from seasons.models.choices import ProposalStatus
from seasons.notices.facts import Situation
from seasons.notices.schemas import NoticeFacts

CAP_WINDOW = timedelta(hours=24)
WITHDRAWN_PROPOSALS_MAX = 3
ROSTER_PER_PLAYER_MAX = 3
ROSTER_KEYS: tuple[str, ...] = ("season.roster_added", "season.roster_removed")


def _proposals_over_cap(proposal: RescheduleProposal) -> bool:
    """A captain who keeps proposing and withdrawing stops reaching the other one."""
    withdrawn = RescheduleProposal.objects.filter(
        match_id=proposal.match_id,
        proposed_by_team_id=proposal.proposed_by_team_id,
        status=ProposalStatus.WITHDRAWN,
        pk__lt=proposal.pk,
        created_at__gte=proposal.created_at - CAP_WINDOW,
    ).count()
    return withdrawn >= WITHDRAWN_PROPOSALS_MAX


def _roster_over_cap(
    notice: SeasonNotice, facts: NoticeFacts, situation: Situation
) -> bool:
    assert situation.member is not None
    # Dropped rows count too: a row is only dropped once it is planned, so
    # leaving them out would make the result depend on worker order.
    earlier = SeasonNotice.objects.filter(
        season_id=notice.season_id,
        pk__lt=notice.pk,
        created_at__gte=notice.created_at - CAP_WINDOW,
    )
    rows = SeasonTeamMember.objects.filter(
        season_id=notice.season_id, user_id=situation.member.user_id
    ).values_list("pk", flat=True)
    to_player = earlier.filter(
        message_key=notice.message_key, facts__member_id__in=list(rows)
    )
    if to_player.count() >= ROSTER_PER_PLAYER_MAX:
        return True
    if facts.as_admin:
        return False
    by_captain = earlier.filter(
        message_key__in=ROSTER_KEYS,
        facts__actor_id=facts.actor_id,
        facts__as_admin=False,
    )
    return by_captain.count() >= 2 * situation.season.roster_max


def over_cap(notice: SeasonNotice, facts: NoticeFacts, situation: Situation) -> bool:
    if notice.message_key == "season.reschedule_proposed":
        assert situation.proposal is not None
        return _proposals_over_cap(situation.proposal)
    if notice.message_key in ROSTER_KEYS:
        return _roster_over_cap(notice, facts, situation)
    return False
