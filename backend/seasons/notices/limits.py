from datetime import timedelta

from seasons.models import RescheduleProposal
from seasons.models.choices import ProposalStatus
from seasons.notices.facts import Situation

CAP_WINDOW = timedelta(hours=24)
WITHDRAWN_PROPOSALS_MAX = 3


def rate_limited(situation: Situation) -> bool:
    """A captain who keeps proposing and withdrawing stops reaching the other one."""
    proposal = situation.proposal
    if proposal is None:
        return False
    withdrawn = RescheduleProposal.objects.filter(
        match_id=proposal.match_id,
        proposed_by_team_id=proposal.proposed_by_team_id,
        status=ProposalStatus.WITHDRAWN,
        pk__lt=proposal.pk,
        created_at__gte=proposal.created_at - CAP_WINDOW,
    ).count()
    return withdrawn >= WITHDRAWN_PROPOSALS_MAX
