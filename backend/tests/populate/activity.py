"""Discord Activity bracket fixture: "Activity Bracket Test" with bracket games."""

from app.models import CustomUser
from org.models import Organization
from tests.data.models import TestUser
from tests.data.organizations import DTX_ORG
from tests.data.tournaments import ACTIVITY_BRACKET_CONFIG
from tests.data.users import ADMIN_USER
from tests.populate.steam import populate_bracket_games_for_tournament
from tests.populate.tournaments import create_dynamic_tournament
from tournament.models import Game

from .constants import DTX_STEAM_LEAGUE_ID
from .utils import ensure_org_user, flush_redis_cache

DOUBLE_ELIM_4_TEAMS: list[dict[str, object]] = [
    {"round": 1, "bracket_type": "winners", "position": 0},
    {"round": 1, "bracket_type": "winners", "position": 1},
    {"round": 1, "bracket_type": "losers", "position": 0},
    {"round": 2, "bracket_type": "winners", "position": 0},
    {"round": 2, "bracket_type": "losers", "position": 0},
    {"round": 1, "bracket_type": "grand_finals", "position": 0},
]
# Live draft is Alpha vs Gamma; e2e/activity/external-images needs Alpha's
# avatar-less members.
ACTIVITY_RADIANT_WIN_PATTERN: tuple[bool, ...] = (True, True)
# Team Alpha's captain; the Activity specs log in as them via Discord.
ACTIVITY_CAPTAIN: TestUser = ADMIN_USER


def _activity_candidates() -> list[CustomUser]:
    """DTX members by pk, with the Discord-linked Activity captain first."""
    members = list(
        CustomUser.objects.filter(org_memberships__organization_id=DTX_ORG.pk).order_by(
            "pk"
        )
    )
    captain = (
        CustomUser.objects.filter(
            pk=ACTIVITY_CAPTAIN.pk,
            discordId__isnull=False,
            steam_account_id__isnull=False,
        )
        .exclude(discordId="")
        .first()
    )
    if captain is None:
        return members
    ensure_org_user(captain, Organization.objects.get(pk=DTX_ORG.pk))
    return [captain, *(user for user in members if user.pk != captain.pk)]


def populate_activity_bracket_data(force: bool = False) -> None:
    candidate_users = _activity_candidates()
    tournament = create_dynamic_tournament(
        ACTIVITY_BRACKET_CONFIG, force=force, candidate_users=candidate_users
    )
    if tournament is None:
        return
    games = Game.objects.filter(tournament=tournament)
    if games.exists():
        if not force:
            print(f"'{tournament.name}' already has bracket games, skipping...")
            return
        games.delete()
    populate_bracket_games_for_tournament(
        tournament,
        ACTIVITY_BRACKET_CONFIG,
        DOUBLE_ELIM_4_TEAMS,
        steam_league_id=DTX_STEAM_LEAGUE_ID,
        radiant_win_pattern=ACTIVITY_RADIANT_WIN_PATTERN,
    )
    flush_redis_cache()
