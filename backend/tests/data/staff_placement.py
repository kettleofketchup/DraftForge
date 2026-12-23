"""Staff placement override E2E test data (#508).

Used by frontend/tests/playwright/e2e/events/staff-placement-overrides.spec.ts.
Created by tests.populate.staff_placement.populate_staff_placement_data
(populate-all and the spec's reset endpoint).

- Org 97 "Staff Placement Org"; user 9670 owns it and hosts the event.
- 9671 is a member who meets every rule.
- 9672 never joins the org and has no Steam ID.

User pks sit below the highest populate-all pk (9963), so auto-pk users created
after populate-all never land on them.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

STAFF_PLACEMENT_ORG: TestOrganization = TestOrganization(
    pk=97,
    name="Staff Placement Org",
    description="Isolated organization for the staff placement override tests.",
    timezone="America/New_York",
)

STAFF_PLACEMENT_DISCORD_BASE: Final[int] = 950_000_000_000_200_000
STAFF_PLACEMENT_STEAM_BASE: Final[int] = 397_000_000


def _user(pk: int, username: str, nickname: str, *, steam: bool = True) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(STAFF_PLACEMENT_DISCORD_BASE + pk),
        steam_id=STAFF_PLACEMENT_STEAM_BASE + pk if steam else None,
    )


STAFF_PLACEMENT_HOST: TestUser = _user(9670, "sp_host", "Placement Host")
STAFF_PLACEMENT_MEMBER: TestUser = _user(9671, "sp_member", "Placement Member")
STAFF_PLACEMENT_OUTSIDER: TestUser = _user(
    9672, "sp_outsider", "Placement Outsider", steam=False
)

STAFF_PLACEMENT_USERS: Final[tuple[TestUser, ...]] = (
    STAFF_PLACEMENT_HOST,
    STAFF_PLACEMENT_MEMBER,
    STAFF_PLACEMENT_OUTSIDER,
)

STAFF_PLACEMENT_EVENT: Final[str] = "Staff placement: members with Steam"
