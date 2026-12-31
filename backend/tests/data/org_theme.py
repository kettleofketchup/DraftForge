"""Organization theme E2E test data.

Created by tests.populate.org_theme.populate_org_theme_data.

- Org 104 "Theme Showcase Org" has a theme, a league tournament with a hero draft
  and a tournament that belongs to it only through an event. Read-only.
- Org 105 "Theme Plain Org" has a tournament and no theme. Read-only.
- Org 106 "Theme Editor Org" is the one the theme editor spec changes and resets.
- User 9730 is admin and 9731 staff of orgs 104 and 106.

Everything is dated 2019 so upcoming and first-page lists stay as other specs expect.
"""

from datetime import UTC, datetime
from typing import Any, Final

from tests.data.models import TestLeague, TestOrganization, TestUser

THEMED_ORG: TestOrganization = TestOrganization(
    pk=104,
    name="Theme Showcase Org",
    description="Isolated organization with its own theme.",
)
PLAIN_ORG: TestOrganization = TestOrganization(
    pk=105,
    name="Theme Plain Org",
    description="Isolated organization without a theme.",
)
EDITOR_ORG: TestOrganization = TestOrganization(
    pk=106,
    name="Theme Editor Org",
    description="Isolated organization for the theme editor tests.",
)

THEMED_THEME: Final[dict[str, Any]] = {
    "base": "aegis",
    "primary": "#0f766e",
    "background_tint": "#1e3a5f",
    "radius": "medium",
}
EDITOR_THEME: Final[dict[str, Any]] = {"base": "tidal"}

THEMED_LEAGUE: TestLeague = TestLeague(
    name="Theme Showcase League",
    steam_league_id=17990,
    organization_names=[THEMED_ORG.name],
)
PLAIN_LEAGUE: TestLeague = TestLeague(
    name="Theme Plain League",
    steam_league_id=17991,
    organization_names=[PLAIN_ORG.name],
)

THEME_ADMIN: TestUser = TestUser(
    pk=9730,
    username="theme_admin",
    nickname="Theme Admin",
    discord_id="950000000000309730",
)
THEME_STAFF: TestUser = TestUser(
    pk=9731,
    username="theme_staff",
    nickname="Theme Staff",
    discord_id="950000000000309731",
)

THEMED_TOURNAMENT: Final[str] = "Theme Showcase Cup"
EVENT_ONLY_TOURNAMENT: Final[str] = "Theme Event Cup"
PLAIN_TOURNAMENT: Final[str] = "Theme Plain Cup"
THEMED_EVENT: Final[str] = "Theme Showcase Event"
THEMED_TEAMS: Final[tuple[str, str]] = ("Theme Team Alpha", "Theme Team Beta")
THEME_DATE: Final[datetime] = datetime(2019, 6, 1, 18, tzinfo=UTC)
