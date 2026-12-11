"""
Constants used for test database population.
"""

from dataclasses import dataclass
from typing import Final

# Re-export from centralized test data
from tests.data import (  # noqa: F401
    DTX_LEAGUE_NAME,
    DTX_ORG_NAME,
    DTX_STEAM_LEAGUE_ID,
    TEST_LEAGUE_NAME,
    TEST_ORG_NAME,
    TEST_STEAM_LEAGUE_ID,
    TOURNAMENT_USERS,
)

# populate_bracket_linking_scenario holds these Friend IDs.
BRACKET_STEAM_ID_BASE: Final[int] = 34272
BRACKET_USER_COUNT: Final[int] = 20

# Dota 2 themed usernames for mock data
MOCK_USERNAMES = [
    "phantom_lancer",
    "anti_mage",
    "crystal_maiden",
    "shadow_fiend",
    "invoker",
    "pudge_master",
    "drow_ranger",
    "juggernaut",
    "faceless_void",
    "earthshaker",
    "lion_finger",
    "witch_doctor",
    "vengeful_spirit",
    "tidehunter",
    "sand_king",
    "axe_dunker",
    "sven_carry",
    "tiny_toss",
    "kunkka_boat",
    "omniknight",
    "chen_micro",
    "enchantress",
    "natures_prophet",
    "treant_protector",
    "io_wisp",
    "slark_escape",
    "lifestealer",
    "lycanthrope",
    "broodmother",
    "spectre",
    "phantom_assassin",
    "templar_assassin",
    "nyx_assassin",
    "bounty_hunter",
    "clinkz",
    "weaver_time",
    "ember_spirit",
    "storm_spirit",
    "earth_spirit",
    "void_spirit",
    "dark_willow",
    "grimstroke",
    "snapfire",
    "hoodwink",
    "dawnbreaker",
    "marci_punch",
    "primal_beast",
    "muerta_ghost",
    "ringmaster",
    "techies_boom",
    "meepo_micro",
    "arc_warden",
    "morphling",
    "terrorblade",
    "naga_siren",
    "medusa_stone",
    "gyrocopter",
    "luna_glaives",
    "chaos_knight",
    "alchemist",
    "wraith_king",
    "dragon_knight",
    "huskar_spear",
    "night_stalker",
    "doom_bringer",
    "beastmaster",
    "brewmaster",
    "magnus_skewer",
    "centaur_warrunner",
    "timbersaw",
    "bristleback",
    "tusk_punch",
    "elder_titan",
    "legion_commander",
    "phoenix_egg",
    "winter_wyvern",
    "oracle_fate",
    "shadow_demon",
    "outworld_destroyer",
    "puck_phase",
    "queen_pain",
    "death_prophet",
    "leshrac",
    "lina_fire",
    "pugna_ward",
    "necrophos",
    "bane_nightmare",
    "razor_static",
    "viper_poison",
    "venomancer",
    "windranger",
    "mirana_arrow",
    "silencer",
    "skywrath",
    "disruptor",
    "keeper_light",
    "rubick_steal",
    "jakiro_heads",
    "ancient_apparition",
    "dazzle",
    "warlock_golem",
    "visage_birds",
    "undying_zombie",
    "abaddon_shield",
    "lich_chain",
]

NAME_SYNC_USERNAME: Final[str] = "name_sync_dragonclaw"
NAME_SYNC_GLOBAL_ONLY_USERNAME: Final[str] = "name_sync_globalonly"

# populate_events_data: both line rules off, for the keep-place E2E.
LINE_ORDER_KEEP_PLACE_EVENT_NAME: Final[str] = "Line Order Keep Place Event"

# populate_steam_verification_data; mirrored in frontend fixtures/constants.ts.
STEAM_VERIFY_EVENT_NAME: Final[str] = "Steam Friend ID Verify Event"
STEAM_VERIFY_UNVERIFIED_USERNAME: Final[str] = "steam_verify_unverified"
STEAM_VERIFY_UNVERIFIED_PK: Final[int] = 5101
STEAM_VERIFY_UNVERIFIED_FRIEND_ID: Final[int] = 939924373
STEAM_VERIFY_VERIFIED_USERNAME: Final[str] = "steam_verify_verified"
STEAM_VERIFY_VERIFIED_PK: Final[int] = 5102
STEAM_VERIFY_VERIFIED_FRIEND_ID: Final[int] = 939924374

# populate_steam_friend_id_check; mirrored in frontend fixtures/constants.ts.
STEAM_FRIEND_ID_CHECK_EVENT_NAME: Final[str] = "Steam Friend ID Check Event"
STEAM_FRIEND_ID_CHECK_UNCHECKED_PK: Final[int] = 5111
STEAM_FRIEND_ID_CHECK_UNCHECKED_USERNAME: Final[str] = "steam_fid_check_unchecked"
STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID: Final[int] = 939924381
STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID: Final[int] = 939924390
STEAM_FRIEND_ID_CHECK_NO_ID_PK: Final[int] = 5112
STEAM_FRIEND_ID_CHECK_NO_ID_USERNAME: Final[str] = "steam_fid_check_no_id"
STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID: Final[int] = 939924391
STEAM_FRIEND_ID_CHECK_FLAGGED_PK: Final[int] = 5113
STEAM_FRIEND_ID_CHECK_FLAGGED_USERNAME: Final[str] = "steam_fid_check_flagged"
STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID: Final[int] = 939924383
STEAM_FRIEND_ID_CHECK_LEGACY_PK: Final[int] = 5114
STEAM_FRIEND_ID_CHECK_LEGACY_USERNAME: Final[str] = "steam_fid_check_legacy"
STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID: Final[int] = 939924384
STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK: Final[int] = 5115
STEAM_FRIEND_ID_CHECK_UNREACHABLE_USERNAME: Final[str] = "steam_fid_check_unreachable"
STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID: Final[int] = 939924385


@dataclass(frozen=True)
class FriendIdCheckUser:
    username: str
    nickname: str
    discord_id: str
    friend_id: int | None
    replacement_friend_id: int | None = None
    not_found: bool = False
    signed_up: bool = False


# Populate state per user; the reset endpoint restores the same state.
STEAM_FRIEND_ID_CHECK_USERS: Final[dict[int, FriendIdCheckUser]] = {
    STEAM_FRIEND_ID_CHECK_UNCHECKED_PK: FriendIdCheckUser(
        username=STEAM_FRIEND_ID_CHECK_UNCHECKED_USERNAME,
        nickname="Unchecked Friend ID",
        discord_id="880000000000101111",
        friend_id=STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
        replacement_friend_id=STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID,
    ),
    STEAM_FRIEND_ID_CHECK_NO_ID_PK: FriendIdCheckUser(
        username=STEAM_FRIEND_ID_CHECK_NO_ID_USERNAME,
        nickname="No Friend ID",
        discord_id="880000000000101112",
        friend_id=None,
        replacement_friend_id=STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID,
    ),
    STEAM_FRIEND_ID_CHECK_FLAGGED_PK: FriendIdCheckUser(
        username=STEAM_FRIEND_ID_CHECK_FLAGGED_USERNAME,
        nickname="Flagged Friend ID",
        discord_id="880000000000101113",
        friend_id=STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID,
        not_found=True,
    ),
    STEAM_FRIEND_ID_CHECK_LEGACY_PK: FriendIdCheckUser(
        username=STEAM_FRIEND_ID_CHECK_LEGACY_USERNAME,
        nickname="Legacy Friend ID",
        discord_id="880000000000101114",
        friend_id=STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID,
        signed_up=True,
    ),
    STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK: FriendIdCheckUser(
        username=STEAM_FRIEND_ID_CHECK_UNREACHABLE_USERNAME,
        nickname="Unreachable Friend ID",
        discord_id="880000000000101115",
        friend_id=STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID,
    ),
}
