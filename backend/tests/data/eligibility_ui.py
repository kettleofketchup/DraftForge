"""Event eligibility UI E2E test data.

Used by frontend/tests/playwright/e2e/events/events-eligibility.spec.ts.
Created by tests.populate.eligibility_ui.populate_eligibility_ui_data.

- Org 95 "Eligibility UI Org" with a synthetic Discord server.
- User 9900 hosts every event and administers the org; 9901-9903 each own one
  scenario so tests never share a signup row.
- One series with no occurrences.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

ELIGIBILITY_UI_ORG: TestOrganization = TestOrganization(
    pk=95,
    name="Eligibility UI Org",
    description="Isolated organization for the event eligibility UI tests.",
    timezone="America/New_York",
)
ELIGIBILITY_UI_GUILD_ID: Final[str] = "950000000000000095"
ELIGIBILITY_UI_CHANNEL_ID: Final[str] = "950000000000000195"
ELIGIBILITY_UI_CHANNEL_LABEL: Final[str] = "Ask in the rank help channel"

ELIGIBILITY_UI_DISCORD_BASE: Final[int] = 950_000_000_000_000_000
ELIGIBILITY_UI_STEAM_BASE: Final[int] = 395_000_000


def _user(
    pk: int, username: str, nickname: str | None, *, steam: bool = True
) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(ELIGIBILITY_UI_DISCORD_BASE + pk),
        steam_id=ELIGIBILITY_UI_STEAM_BASE + pk if steam else None,
    )


ELIGIBILITY_UI_HOST: TestUser = _user(9900, "el_host", "Eligibility Host")
# No nickname: a refusal the signup form cannot fix.
ELIGIBILITY_UI_REFUSED: TestUser = _user(9901, "el_refused", None)
# Only the Friend ID is missing, which the signup form collects.
ELIGIBILITY_UI_FRIEND_ID: TestUser = _user(
    9902, "el_friend_id", "Eligibility Friend", steam=False
)
# No nickname on a pending-approval event; the spec fixes it and re-checks.
ELIGIBILITY_UI_PENDING: TestUser = _user(9903, "el_pending", None)

ELIGIBILITY_UI_USERS: Final[tuple[TestUser, ...]] = (
    ELIGIBILITY_UI_HOST,
    ELIGIBILITY_UI_REFUSED,
    ELIGIBILITY_UI_FRIEND_ID,
    ELIGIBILITY_UI_PENDING,
)

EVENT_REFUSE_HELP: Final[str] = "Eligibility: refuse with help"
EVENT_REFUSE_FRIEND_ID: Final[str] = "Eligibility: refuse, Friend ID only"
EVENT_PENDING_APPROVAL: Final[str] = "Eligibility: pending approval"

# Edited through the series form's Eligibility tab.
ELIGIBILITY_UI_SERIES: Final[str] = "Eligibility: weekly series"

ELIGIBILITY_UI_EVENTS: Final[tuple[str, ...]] = (
    EVENT_REFUSE_HELP,
    EVENT_REFUSE_FRIEND_ID,
    EVENT_PENDING_APPROVAL,
)
