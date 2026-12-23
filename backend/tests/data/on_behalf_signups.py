"""On-behalf signup E2E test data.

Used by frontend/tests/playwright/e2e/events/on-behalf-signups.spec.ts.
Created by tests.populate.on_behalf_signups.populate_on_behalf_signups_data
(populate-all and the spec's reset endpoint).

- Org 99 "On Behalf Org"; user 9680 owns it and hosts the event.
- 9681 is the member who signs others up.
- 9682 is a member with a complete profile and a Friend ID.
- 9683 is a member with neither, so signing them up is refused.

User pks sit below the highest populate-all pk (9702), so auto-pk users created
after populate-all never land on them.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

ON_BEHALF_ORG: TestOrganization = TestOrganization(
    pk=99,
    name="On Behalf Org",
    description="Isolated organization for the on-behalf signup tests.",
    timezone="America/New_York",
)
ON_BEHALF_GUILD_ID: Final[str] = "900000000000000099"

ON_BEHALF_DISCORD_BASE: Final[int] = 950_000_000_000_300_000
ON_BEHALF_STEAM_BASE: Final[int] = 399_000_000


def _user(pk: int, username: str, nickname: str, *, steam: bool = True) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(ON_BEHALF_DISCORD_BASE + pk),
        steam_id=ON_BEHALF_STEAM_BASE + pk if steam else None,
    )


ON_BEHALF_HOST: TestUser = _user(9680, "ob_host", "On Behalf Host")
ON_BEHALF_ACTOR: TestUser = _user(9681, "ob_actor", "Signup Friend")
ON_BEHALF_READY: TestUser = _user(9682, "ob_ready", "Ready Member")
ON_BEHALF_INCOMPLETE: TestUser = _user(
    9683, "ob_incomplete", "Incomplete Member", steam=False
)

ON_BEHALF_USERS: Final[tuple[TestUser, ...]] = (
    ON_BEHALF_HOST,
    ON_BEHALF_ACTOR,
    ON_BEHALF_READY,
    ON_BEHALF_INCOMPLETE,
)

ON_BEHALF_RANK: Final[str] = "Phantom 4 (e2e)"
ON_BEHALF_EVENT: Final[str] = "On behalf: friends welcome"
