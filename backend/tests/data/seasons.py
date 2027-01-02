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

DemoScenario = Literal["demo_organizer", "demo_captains"]

DEMO_SCENARIOS: Final[tuple[DemoScenario, ...]] = ("demo_organizer", "demo_captains")
DEMO_ORG_PKS: Final[dict[str, int]] = {"demo_organizer": 1303, "demo_captains": 1304}
DEMO_LEAGUE_PKS: Final[dict[str, tuple[int, int]]] = {
    "demo_organizer": (1306, 1307),
    "demo_captains": (1308, 1309),
}
DEMO_USER_PK_BASES: Final[dict[str, int]] = {
    "demo_organizer": 13150,
    "demo_captains": 13200,
}
DEMO_USER_PK_LAST: Final[int] = 13249
DEMO_STEAM_LEAGUE_IDS: Final[dict[str, tuple[int, int]]] = {
    "demo_organizer": (18306, 18307),
    "demo_captains": (18308, 18309),
}
DEMO_USERNAME_PREFIXES: Final[dict[str, str]] = {
    "demo_organizer": "demo_org",
    "demo_captains": "demo_cap",
}
DEMO_ORG_NAMES: Final[dict[str, str]] = {
    "demo_organizer": "Demo Gaming League",
    "demo_captains": "Demo Captains League",
}
DEMO_LEAGUE_NAMES: Final[dict[str, str]] = {
    "demo_organizer": "Demo Weekly League",
    "demo_captains": "Demo Captains Cup",
}
DEMO_ROLES: Final[dict[str, tuple[tuple[str, str], ...]]] = {
    "demo_organizer": (
        ("admin", "Morgan"),
        ("staff", "Quinn"),
        ("team1_captain", "Ember"),
        ("team1_p2", "Ash"),
        ("team2_captain", "Vale"),
        ("team2_p2", "Sable"),
        ("team3_captain", "Kite"),
        ("team3_p2", "Wren"),
        ("team4_captain", "Rook"),
        ("team4_p2", "Brook"),
    ),
    "demo_captains": (
        ("admin", "Harper"),
        ("staff", "Jules"),
        ("team1_captain", "Ember"),
        ("team1_p2", "Ash"),
        ("team1_p3", "Flint"),
        ("team2_captain", "Vale"),
        ("team2_p2", "Sable"),
        ("team3_captain", "Kite"),
        ("team3_p2", "Wren"),
        ("team4_captain", "Rook"),
        ("team4_p2", "Brook"),
        ("free_player", "Pike"),
    ),
}
DEMO_TEAM_NAMES: Final[tuple[str, ...]] = (
    "Radiant Rush",
    "Tidebreakers",
    "Night Stalkers",
    "Dire Wolves",
)


def _demo_username(scenario: str, role: str) -> str:
    return f"{DEMO_USERNAME_PREFIXES[scenario]}_{role.lower()}"


DEMO_SEASON_ORGS: Final[dict[str, TestOrganization]] = {
    scenario: TestOrganization(
        pk=DEMO_ORG_PKS[scenario], name=DEMO_ORG_NAMES[scenario], timezone="UTC"
    )
    for scenario in DEMO_SCENARIOS
}

DEMO_SEASON_LEAGUES: Final[dict[str, TestLeague]] = {
    scenario: TestLeague(
        pk=DEMO_LEAGUE_PKS[scenario][0],
        name=DEMO_LEAGUE_NAMES[scenario],
        steam_league_id=DEMO_STEAM_LEAGUE_IDS[scenario][0],
        timezone="UTC",
    )
    for scenario in DEMO_SCENARIOS
}

DEMO_SEASON_DISABLED_LEAGUES: Final[dict[str, TestLeague]] = {
    scenario: TestLeague(
        pk=DEMO_LEAGUE_PKS[scenario][1],
        name=f"{DEMO_LEAGUE_NAMES[scenario]} Off",
        steam_league_id=DEMO_STEAM_LEAGUE_IDS[scenario][1],
        timezone="UTC",
    )
    for scenario in DEMO_SCENARIOS
}

DEMO_SEASON_USERS: Final[dict[str, dict[str, TestUser]]] = {
    scenario: {
        role: TestUser(
            pk=DEMO_USER_PK_BASES[scenario] + offset,
            username=_demo_username(scenario, role),
            nickname=nickname,
        )
        for offset, (role, nickname) in enumerate(DEMO_ROLES[scenario])
    }
    for scenario in DEMO_SCENARIOS
}

DEMO_SEASON_ALL_USERS: Final[list[TestUser]] = [
    user for users in DEMO_SEASON_USERS.values() for user in users.values()
]
