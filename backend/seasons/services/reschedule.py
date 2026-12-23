from collections.abc import Iterable

from seasons.models import RescheduleProposal, SeasonMatch
from seasons.models.choices import ProposalStatus


def supersede_pending(match: SeasonMatch) -> None:
    supersede_pending_for([match.pk])


def supersede_pending_for(match_ids: Iterable[int]) -> int:
    ids = list(match_ids)
    if not ids:
        return 0
    return RescheduleProposal.objects.filter(
        match_id__in=ids, status=ProposalStatus.PENDING
    ).update(status=ProposalStatus.SUPERSEDED)
