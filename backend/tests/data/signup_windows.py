"""Sign-up window E2E test data (#504).

Used by frontend/tests/playwright/e2e/events/signup-windows.spec.ts.
Created by tests.populate.signup_windows.populate_signup_windows_data, which
only the spec's reset endpoint runs (not part of populate-all).

- Org 94 "Signup Windows Org" with the Contributions feature on.
- User 9800 hosts (staff rank); 9801 holds contribution points; 9802 and 9803
  are ordinary members, one per scenario.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

SIGNUP_WINDOWS_ORG: TestOrganization = TestOrganization(
    pk=94,
    name="Signup Windows Org",
    description="Isolated organization for the sign-up window tests.",
    timezone="America/New_York",
)

SIGNUP_WINDOWS_DISCORD_BASE: Final[int] = 940_000_000_000_000_000
SIGNUP_WINDOWS_STEAM_BASE: Final[int] = 394_000_000


def _user(pk: int, username: str, nickname: str) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(SIGNUP_WINDOWS_DISCORD_BASE + pk),
        steam_id=SIGNUP_WINDOWS_STEAM_BASE + pk,
    )


SIGNUP_WINDOWS_HOST: TestUser = _user(9800, "sw_host", "Window Host")
SIGNUP_WINDOWS_CONTRIBUTOR: TestUser = _user(9801, "sw_contributor", "Window Helper")
SIGNUP_WINDOWS_MEMBER: TestUser = _user(9802, "sw_member", "Window Member")
SIGNUP_WINDOWS_LATE: TestUser = _user(9803, "sw_late", "Window Latecomer")

SIGNUP_WINDOWS_USERS: Final[tuple[TestUser, ...]] = (
    SIGNUP_WINDOWS_HOST,
    SIGNUP_WINDOWS_CONTRIBUTOR,
    SIGNUP_WINDOWS_MEMBER,
    SIGNUP_WINDOWS_LATE,
)

SIGNUP_WINDOWS_CONTRIBUTOR_POINTS: Final[int] = 5
# Everyone opens in two days; staff and contributors are already open.
SIGNUP_WINDOWS_NORMAL_OPENS_IN_HOURS: Final[int] = 48
SIGNUP_WINDOWS_STAFF_LEAD_MINUTES: Final[int] = 4 * 24 * 60
SIGNUP_WINDOWS_CONTRIBUTOR_LEAD_MINUTES: Final[int] = 3 * 24 * 60

EVENT_EARLY: Final[str] = "Windows: early ranks"
EVENT_LATE: Final[str] = "Windows: open until the end"

SIGNUP_WINDOWS_EVENTS: Final[tuple[str, ...]] = (EVENT_EARLY, EVENT_LATE)
