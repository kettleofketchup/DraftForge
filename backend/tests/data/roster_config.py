"""Roster configuration UI E2E test data.

Used by frontend/tests/playwright/e2e/events/roster-config.spec.ts.
Created by tests.populate.roster_config.populate_roster_config_data
(populate-all and the spec's reset endpoint).

- Org 103 "Roster Config Org"; user 9720 owns it.
- One series and one upcoming event, both on a single roster.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

ROSTER_CONFIG_ORG: TestOrganization = TestOrganization(
    pk=103,
    name="Roster Config Org",
    description="Isolated organization for the roster configuration tests.",
    timezone="America/New_York",
)
ROSTER_CONFIG_GUILD_ID: Final[str] = "900000000000000103"

ROSTER_CONFIG_OWNER: TestUser = TestUser(
    pk=9720,
    username="rc_owner",
    nickname="Roster Config Owner",
    discord_id="950000000000309720",
)

ROSTER_CONFIG_SERIES: Final[str] = "Roster Config Series"
ROSTER_CONFIG_EVENT: Final[str] = "Roster Config Event"
