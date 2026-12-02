from typing import Final

ORG_NAME: Final[str] = "Navigation Test Org"
ROLE_USERNAMES: Final[dict[str, str]] = {
    "admin": "nav_admin",
    "member": "nav_member",
    "outsider": "nav_outsider",
}
LEAGUE_NAMES: Final[tuple[str, str]] = (
    "Navigation Test League One",
    "Navigation Test League Two",
)
EVENT_NAMES: Final[tuple[str, str]] = (
    "Navigation Test Event One",
    "Navigation Test Event Two",
)
