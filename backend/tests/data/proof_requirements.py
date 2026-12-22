"""Steam ID and proof requirement E2E test data (#505).

Used by frontend/tests/playwright/e2e/events/proof-requirements.spec.ts.
Created by tests.populate.proof_requirements.populate_proof_requirements_data.

- Org 98 "Proof Requirements Org"; user 9960 owns it and hosts both events.
- 9961 has a rank screenshot staff have not validated and a held signup.
- 9962 has no Steam ID.
- 9963 is a plain member who views the held signup.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

PROOF_ORG: TestOrganization = TestOrganization(
    pk=98,
    name="Proof Requirements Org",
    description="Isolated organization for the Steam ID and proof tests.",
    timezone="America/New_York",
)

PROOF_DISCORD_BASE: Final[int] = 980_000_000_000_000_000


def _user(pk: int, username: str, nickname: str) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(PROOF_DISCORD_BASE + pk),
    )


PROOF_HOST: TestUser = _user(9960, "pr_host", "Proof Host")
PROOF_HELD: TestUser = _user(9961, "pr_held", "Held Member")
PROOF_NO_STEAM: TestUser = _user(9962, "pr_no_steam", "No Steam Member")
PROOF_VIEWER: TestUser = _user(9963, "pr_viewer", "Viewing Member")

PROOF_USERS: Final[tuple[TestUser, ...]] = (
    PROOF_HOST,
    PROOF_HELD,
    PROOF_NO_STEAM,
    PROOF_VIEWER,
)

PROOF_HELD_STEAM_ACCOUNT_ID: Final[int] = 98_000_961
PROOF_RANK_SCREENSHOT: Final[str] = "https://example.com/proof/rank.png"
EVENT_PROOF: Final[str] = "Proof: validate rank"
EVENT_STEAM: Final[str] = "Proof: Steam games"
