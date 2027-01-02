from datetime import datetime, timedelta

from seasons.models import RescheduleProposal, SeasonNotice, SeasonTeamMember
from seasons.models.choices import ProposalStatus
from seasons.notices.facts import Situation
from seasons.notices.schemas import NoticeFacts

CAP_WINDOW = timedelta(hours=24)
WITHDRAWN_PROPOSALS_MAX = 3
ROSTER_PER_PLAYER_MAX = 3
# How often two captains may move a match before its messages are held back.
CAPTAIN_MOVES_MAX = 3
MOVE_HOLD_MAX = timedelta(hours=2)
MOVE_KEYS: tuple[str, ...] = ("season.match_time_changed", "season.match_reminder")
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


def held_until(
    notice: SeasonNotice, facts: NoticeFacts, situation: Situation, now: datetime
) -> datetime | None:
    """When players may hear of a time the captains set after too many moves.

    None when the cap does not apply. Each move restarts the wait, so only the
    time they settle on is sent.
    """
    match = situation.match
    if notice.message_key not in MOVE_KEYS or facts.by_staff or match is None:
        return None
    assert match.scheduled_at is not None
    moves = list(
        RescheduleProposal.objects.filter(
            match_id=match.pk,
            status=ProposalStatus.ACCEPTED,
            responded_at__isnull=False,
        )
        .order_by("-responded_at", "-pk")
        .values_list("responded_at", "proposed_at")[: CAPTAIN_MOVES_MAX + 1]
    )
    if len(moves) <= CAPTAIN_MOVES_MAX:
        return None
    moved_at, moved_to = moves[0]
    if moved_to != match.scheduled_at or now - moved_at >= CAP_WINDOW:
        return None
    if moved_at - moves[-1][0] >= CAP_WINDOW:
        return None
    return moved_at + min(MOVE_HOLD_MAX, (match.scheduled_at - moved_at) / 2)


def over_cap(notice: SeasonNotice, facts: NoticeFacts, situation: Situation) -> bool:
    if notice.message_key == "season.reschedule_proposed":
        assert situation.proposal is not None
        return _proposals_over_cap(situation.proposal)
    if notice.message_key in ROSTER_KEYS:
        return _roster_over_cap(notice, facts, situation)
    return False
