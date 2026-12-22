"""Members-only signup E2E test data.

Used by frontend/tests/playwright/e2e/events/members-only-signups.spec.ts.
Created by tests.populate.members_only_signups.populate_members_only_signups_data
(populate-all and the spec's reset endpoint).

- Org 96 "Members Only Org" with a synthetic Discord server.
- User 9660 owns it and hosts the event; 9661 never joins the org.

User pks sit below the highest populate-all pk (9702), so auto-pk users created
after populate-all never land on them.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

MEMBERS_ONLY_ORG: TestOrganization = TestOrganization(
    pk=96,
    name="Members Only Org",
    description="Isolated organization for the members-only signup tests.",
    timezone="America/New_York",
)
MEMBERS_ONLY_GUILD_ID: Final[str] = "900000000000000096"

MEMBERS_ONLY_DISCORD_BASE: Final[int] = 950_000_000_000_100_000
MEMBERS_ONLY_STEAM_BASE: Final[int] = 395_000_000


def _user(pk: int, username: str, nickname: str) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(MEMBERS_ONLY_DISCORD_BASE + pk),
        steam_id=MEMBERS_ONLY_STEAM_BASE + pk,
    )


MEMBERS_ONLY_HOST: TestUser = _user(9660, "mo_host", "Members Only Host")
MEMBERS_ONLY_OUTSIDER: TestUser = _user(9661, "mo_outsider", "Members Only Outsider")

MEMBERS_ONLY_USERS: Final[tuple[TestUser, ...]] = (
    MEMBERS_ONLY_HOST,
    MEMBERS_ONLY_OUTSIDER,
)

# Open to anyone; the spec makes it members-only through the edit form.
MEMBERS_ONLY_EVENT: Final[str] = "Members only: open until edited"
