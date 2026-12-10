"""Member RSVP restriction E2E test data.

Used by frontend/tests/playwright/e2e/events/rsvp-restrictions.spec.ts.
Created by tests.populate.rsvp_restrictions.populate_rsvp_restrictions_data.

- Org 93 "RSVP Restrictions Org"; user 9700 owns it and hosts the event.
- 9701 holds an active restriction and tries to sign up.
- 9702 starts unrestricted; staff restrict and lift them.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

RSVP_RESTRICTIONS_ORG: TestOrganization = TestOrganization(
    pk=93,
    name="RSVP Restrictions Org",
    description="Isolated organization for the RSVP restriction tests.",
    timezone="America/New_York",
)

RSVP_RESTRICTIONS_DISCORD_BASE: Final[int] = 930_000_000_000_000_000


def _user(pk: int, username: str, nickname: str) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(RSVP_RESTRICTIONS_DISCORD_BASE + pk),
    )


RSVP_RESTRICTIONS_HOST: TestUser = _user(9700, "rr_host", "Restriction Host")
RSVP_RESTRICTIONS_RESTRICTED: TestUser = _user(
    9701, "rr_restricted", "Restricted Member"
)
RSVP_RESTRICTIONS_MEMBER: TestUser = _user(9702, "rr_member", "Plain Member")

RSVP_RESTRICTIONS_USERS: Final[tuple[TestUser, ...]] = (
    RSVP_RESTRICTIONS_HOST,
    RSVP_RESTRICTIONS_RESTRICTED,
    RSVP_RESTRICTIONS_MEMBER,
)

RSVP_RESTRICTIONS_REASON: Final[str] = "Synthetic: three late cancels"
EVENT_MAYBE_ONLY: Final[str] = "Restrictions: Maybe only"
