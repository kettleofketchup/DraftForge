"""Isolated server-management guild and roster fixtures."""

from copy import deepcopy
from typing import Any, Final

from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.server_management.constants import MANAGEABLE_OVERWRITE_MASK
from tests.data.models import (
    TestLeague,
    TestOrganization,
    TestTeam,
    TestTournament,
    TestUser,
)

DSM_GUILD_ID: Final[str] = "900000000000000080"
DSM_BOT_ID: Final[str] = "900000000000000081"
DSM_BOT_ROLE_ID: Final[str] = "900000000000000082"
DSM_ADMIN_ROLE_ID: Final[str] = "900000000000000083"
DSM_STAFF_ROLE_ID: Final[str] = "900000000000000084"
DSM_CATEGORY_ID: Final[str] = "900000000000000085"
DSM_VOICE_IDS: Final[tuple[str, str]] = ("900000000000000086", "900000000000000087")
DSM_ADOPT_ROLE_ID: Final[str] = "900000000000000088"
DSM_ORG = TestOrganization(
    pk=80, name="Server Management Org", discord_server_id=DSM_GUILD_ID
)
DSM_LEAGUE = TestLeague(
    pk=80,
    name="Server Management League",
    steam_league_id=17980,
    organization_names=[DSM_ORG.name],
)


def _user(pk: int, name: str, **kwargs: Any) -> TestUser:
    return TestUser(
        pk=pk,
        username=f"dsm_{name}",
        nickname=f"DSM {name.replace('_', ' ').title()}",
        discord_id=str(900000000000000000 + pk),
        **kwargs,
    )


DSM_ADMIN = _user(7400, "admin")
DSM_STAFF = _user(7401, "staff")
DSM_MEMBER = _user(7402, "member")
DSM_LEAGUE_STAFF = _user(7403, "league_staff")
DSM_SITE_ADMIN = _user(7404, "site_admin", is_staff=True, is_superuser=True)
DSM_OWNER = _user(7405, "owner")
DSM_PLAYERS = tuple(_user(pk, f"player_{pk - 7409}") for pk in range(7410, 7420))
DSM_USERS = (
    DSM_ADMIN,
    DSM_STAFF,
    DSM_MEMBER,
    DSM_LEAGUE_STAFF,
    DSM_SITE_ADMIN,
    DSM_OWNER,
    *DSM_PLAYERS,
)
DSM_EVENT_PK: Final[int] = 980
DSM_TOURNAMENT = TestTournament(
    pk=280,
    name="Server Management Tournament",
    organization_pk=80,
    league_name=DSM_LEAGUE.name,
    state="in_progress",
    teams=[
        TestTeam(
            name="DSM Team Alpha", captain=DSM_PLAYERS[0], members=list(DSM_PLAYERS[:5])
        ),
        TestTeam(
            name="DSM Team Beta", captain=DSM_PLAYERS[5], members=list(DSM_PLAYERS[5:])
        ),
    ],
)
DSM_EVENT_NAME: Final[str] = "Server Management Team Event"
DSM_EVENT_TEAM_NAMES: Final[tuple[str, str]] = ("DSM Event Alpha", "DSM Event Beta")
DSM_SCENARIO_NAMES: Final[frozenset[str]] = frozenset(
    {
        "all_granted",
        "missing_manage_roles",
        "role_above_bot",
        "adoptable_role_with_permissions",
        "private_child",
        "no_lobby",
    }
)


def dsm_scenario(name: str) -> dict[str, Any]:
    if name not in DSM_SCENARIO_NAMES:
        raise KeyError(name)
    bot_bits = MANAGEABLE_OVERWRITE_MASK
    if name == "missing_manage_roles":
        bot_bits &= ~BIT[F.MANAGE_ROLES]
    roles = [
        {
            "id": DSM_GUILD_ID,
            "name": "@everyone",
            "position": 0,
            "permissions": str(BIT[F.VIEW_CHANNEL] | BIT[F.CONNECT]),
            "managed": False,
        },
        {
            "id": DSM_BOT_ROLE_ID,
            "name": "DraftForge Bot",
            "position": 10,
            "permissions": str(bot_bits),
            "managed": True,
        },
        {
            "id": DSM_ADMIN_ROLE_ID,
            "name": "DF Admin",
            "position": 11 if name == "role_above_bot" else 2,
            "permissions": "0",
            "managed": False,
        },
        {
            "id": DSM_STAFF_ROLE_ID,
            "name": "DF Staff",
            "position": 1,
            "permissions": "0",
            "managed": False,
        },
        {
            "id": DSM_ADOPT_ROLE_ID,
            "name": "Tournament Helpers",
            "position": 3,
            "permissions": str(BIT[F.MOVE_MEMBERS])
            if name == "adoptable_role_with_permissions"
            else "0",
            "managed": False,
        },
    ]
    for role in roles:
        role.update(mentionable=False, color=0, hoist=False)
    channels = [
        {
            "id": DSM_CATEGORY_ID,
            "guild_id": DSM_GUILD_ID,
            "name": "Tournament Category",
            "type": 4,
            "parent_id": None,
            "permission_overwrites": [],
        },
        *[
            {
                "id": cid,
                "guild_id": DSM_GUILD_ID,
                "name": f"Settings Voice {i + 1}",
                "type": 2,
                "parent_id": DSM_CATEGORY_ID,
                "permission_overwrites": [],
                "user_limit": 5,
            }
            for i, cid in enumerate(DSM_VOICE_IDS)
        ],
    ]
    if name == "private_child":
        channels[-1]["permission_overwrites"] = [
            {
                "id": DSM_GUILD_ID,
                "type": 0,
                "allow": "0",
                "deny": str(BIT[F.VIEW_CHANNEL]),
            }
        ]
    members = [
        {
            "user": {"id": u.discord_id},
            "roles": [],
            "communication_disabled_until": None,
        }
        for u in DSM_USERS
    ]
    members.append(
        {
            "user": {"id": DSM_BOT_ID},
            "roles": [DSM_BOT_ROLE_ID],
            "communication_disabled_until": None,
        }
    )
    return deepcopy(
        {
            "bot_id": DSM_BOT_ID,
            "owner_id": DSM_ADMIN.discord_id,
            "roles": roles,
            "channels": channels,
            "members": members,
            "voice_states": {
                u.discord_id: DSM_VOICE_IDS[i // 5]
                for i, u in enumerate(DSM_PLAYERS[:-1])
            },
            "next_id": 900000000000080000,
        }
    )


def dsm_permission_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(
        {
            "/users/@me": {"id": DSM_BOT_ID},
            f"/guilds/{DSM_GUILD_ID}": {
                "id": DSM_GUILD_ID,
                "owner_id": scenario["owner_id"],
                "roles": scenario["roles"],
            },
            f"/guilds/{DSM_GUILD_ID}/channels": scenario["channels"],
            **{
                f"/guilds/{DSM_GUILD_ID}/members/{m['user']['id']}": m
                for m in scenario["members"]
            },
        }
    )
