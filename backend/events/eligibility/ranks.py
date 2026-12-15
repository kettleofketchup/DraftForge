"""Which sign-up window ranks a member holds for an event."""

from app.models import CustomUser
from events.constants import SignupRank
from events.models import Event
from events.permissions import has_event_operator_access
from org.models import OrgUser
from org.standing import api as standing


def member_ranks(
    event: Event, user: CustomUser, org_user: OrgUser | None
) -> frozenset[SignupRank]:
    """Every rank ``user`` holds; NORMAL always. Ranks without a lead are skipped."""
    ranks = {SignupRank.NORMAL}
    if event.staff_signup_lead_minutes and has_event_operator_access(user, event):
        ranks.add(SignupRank.STAFF)
    if (
        event.contributor_signup_lead_minutes
        and org_user is not None
        and standing.is_contributor(org_user, min_points=event.contributor_min_points)
    ):
        ranks.add(SignupRank.CONTRIBUTOR)
    return frozenset(ranks)
