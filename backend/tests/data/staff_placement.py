"""Staff placement override E2E test data (#508).

Used by frontend/tests/playwright/e2e/events/staff-placement-overrides.spec.ts.
Created by tests.populate.staff_placement.populate_staff_placement_data
(populate-all and the spec's reset endpoint).

- Org 97 "Staff Placement Org"; user 9670 owns it and hosts the event.
- 9671 is a member who meets every rule.
- 9672 never joins the org and has no Steam ID.

A second event, "Staff placement: gated rosters" (#524), has rosters upper
(3000-3400) and lower (up to 3200) on reported Dota MMR, each full with two
members (9673-9676). 9677 fits both gates and awaits sort, 9678 is outside
every band of both gates, and 9679 is a Maybe on upper's fill list.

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

STAFF_PLACEMENT_GATED_EVENT: Final[str] = "Staff placement: gated rosters"
STAFF_PLACEMENT_UPPER_KEY: Final[str] = "upper"
STAFF_PLACEMENT_LOWER_KEY: Final[str] = "lower"
STAFF_PLACEMENT_BAND_SIZE: Final[int] = 200
STAFF_PLACEMENT_BAND_COUNT: Final[int] = 2


def _gated(pk: int, username: str, nickname: str, mmr: int) -> TestUser:
    return _user(pk, username, nickname).model_copy(update={"mmr": mmr})


STAFF_PLACEMENT_UPPER_SEATED: Final[tuple[TestUser, ...]] = (
    _gated(9673, "sp_upper_one", "Upper Seat One", 3300),
    _gated(9674, "sp_upper_two", "Upper Seat Two", 3350),
)
STAFF_PLACEMENT_LOWER_SEATED: Final[tuple[TestUser, ...]] = (
    _gated(9675, "sp_lower_one", "Lower Seat One", 2800),
    _gated(9676, "sp_lower_two", "Lower Seat Two", 2900),
)
STAFF_PLACEMENT_AWAITING_SORT: TestUser = _gated(
    9677, "sp_awaiting_sort", "Awaiting Sort", 3100
)
STAFF_PLACEMENT_OUT_OF_RANGE: TestUser = _gated(
    9678, "sp_out_of_range", "Out Of Range", 4000
)
STAFF_PLACEMENT_FILL_MAYBE: TestUser = _gated(9679, "sp_fill_maybe", "Fill Maybe", 3300)

STAFF_PLACEMENT_GATED_USERS: Final[tuple[TestUser, ...]] = (
    *STAFF_PLACEMENT_UPPER_SEATED,
    *STAFF_PLACEMENT_LOWER_SEATED,
    STAFF_PLACEMENT_AWAITING_SORT,
    STAFF_PLACEMENT_OUT_OF_RANGE,
    STAFF_PLACEMENT_FILL_MAYBE,
)
