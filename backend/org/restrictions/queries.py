"""Read-side helpers for member RSVP restrictions."""

from __future__ import annotations

import datetime

from org.models import OrgUser
from org.models_restrictions import MemberRsvpRestriction


def active_restriction(
    org_user: OrgUser, now: datetime.datetime
) -> MemberRsvpRestriction | None:
    """The member's newest active restriction, read fresh (never cached)."""
    return (
        MemberRsvpRestriction.objects.nocache()
        .filter(org_user=org_user)
        .active(now)
        .first()
    )
