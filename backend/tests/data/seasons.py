from typing import Final, Literal

from tests.data.models import TestLeague, TestOrganization, TestUser

SeasonScenario = Literal["registration", "regular", "playoffs"]

SCENARIOS: Final[tuple[SeasonScenario, ...]] = ("registration", "regular", "playoffs")
SHORT: Final[dict[str, str]] = {
    "registration": "reg",
    "regular": "regular",
    "playoffs": "playoffs",
}
ORG_PK_BASE: Final[int] = 1300
LEAGUE_PK_BASE: Final[int] = 1300
USER_PK_BASE: Final[int] = 13000
USERS_PER_SCENARIO: Final[int] = 50
STEAM_LEAGUE_ID_BASE: Final[int] = 18300

COMMON_ROLES: Final[tuple[str, ...]] = ("admin", "staff", "outsider")
REGISTRATION_ROLES: Final[tuple[str, ...]] = (
    "captainA",
    "pendingMember",
    "captainB",
    "approvedPlayer",
    "freeCaptain",
    "member",
)
TEAM_COUNTS: Final[dict[str, int]] = {"registration": 0, "regular": 6, "playoffs": 4}


def _team_roles(teams: int) -> tuple[str, ...]:
    return tuple(
        role
        for n in range(1, teams + 1)
        for role in (f"team{n}_captain", f"team{n}_p2")
    )


def scenario_roles(scenario: str) -> tuple[str, ...]:
    if scenario == "registration":
        return COMMON_ROLES + REGISTRATION_ROLES
    return COMMON_ROLES + _team_roles(TEAM_COUNTS[scenario])


def _username(scenario: str, role: str) -> str:
    return f"season_{SHORT[scenario]}_{role.lower()}"


SEASON_ORGS: Final[dict[str, TestOrganization]] = {
    scenario: TestOrganization(
        pk=ORG_PK_BASE + i,
        name=f"Season Fixture {scenario.title()}",
        timezone="UTC",
    )
    for i, scenario in enumerate(SCENARIOS)
}

SEASON_LEAGUES: Final[dict[str, TestLeague]] = {
    scenario: TestLeague(
        pk=LEAGUE_PK_BASE + 2 * i,
        name=f"Season Fixture League {scenario.title()}",
        steam_league_id=STEAM_LEAGUE_ID_BASE + 2 * i,
        timezone="UTC",
    )
    for i, scenario in enumerate(SCENARIOS)
}

SEASON_DISABLED_LEAGUES: Final[dict[str, TestLeague]] = {
    scenario: TestLeague(
        pk=LEAGUE_PK_BASE + 2 * i + 1,
        name=f"Season Fixture League {scenario.title()} Off",
        steam_league_id=STEAM_LEAGUE_ID_BASE + 2 * i + 1,
        timezone="UTC",
    )
    for i, scenario in enumerate(SCENARIOS)
}

SEASON_USERS: Final[dict[str, dict[str, TestUser]]] = {
    scenario: {
        role: TestUser(
            pk=USER_PK_BASE + USERS_PER_SCENARIO * i + offset,
            username=_username(scenario, role),
        )
        for offset, role in enumerate(scenario_roles(scenario))
    }
    for i, scenario in enumerate(SCENARIOS)
}

SEASON_ALL_USERS: Final[list[TestUser]] = [
    user for users in SEASON_USERS.values() for user in users.values()
]
