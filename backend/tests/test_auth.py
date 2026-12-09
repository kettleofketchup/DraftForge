# Reference: docs/testing/auth/fixtures.md
# If you update these fixtures, also update the documentation!
#
import logging
import random
import uuid
from collections.abc import Callable

from asgiref.sync import async_to_sync
from cacheops import invalidate_model, invalidate_obj
from channels.layers import get_channel_layer
from django.contrib.auth import login
from django.db import transaction
from django.db.models import Q
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from social_django.models import UserSocialAuth

from app.models import CustomUser
from common.game import GameType
from common.utils import isTestEnvironment
from discordbot.models import DiscordEvent, DiscordEventLog
from draft.models import Draft
from events.constants import EventState
from events.models import (
    Event,
    EventRepeater,
    EventSignup,
    RepeaterSubscription,
)
from events.repeater import generate_events_for_repeater
from events.signups.ledger import SignupActor
from events.signups.lifecycle import process_rsvp
from events.tasks import sync_discord_events
from league.models import League, LeagueUser
from org.mmr import game_mmrs_prefetch, get_org_mmr, get_org_mmrs
from org.models import Organization, OrgUser
from org.serializers import ProfileClaimRequestSerializer
from tests.data.organizations import E2E_TEMP_EVENT_PREFIX
from tests.data.tournaments import (
    BRACKET_PLACEMENT_DOUBLE_TOURNAMENT,
    BRACKET_PLACEMENT_SINGLE_TOURNAMENT,
    BRACKET_UNSET_WINNER_TOURNAMENT,
    PLACEMENT_REOPEN_CONFLICT_TOURNAMENT,
    SHUFFLE_TIE_TOURNAMENT,
)
from tests.data.users import (
    ADMIN_USER,
    AUTH_MATRIX_LEAGUE_ADMIN_USER,
    AUTH_MATRIX_LEAGUE_STAFF_USER,
    AUTH_MATRIX_ORG_ADMIN_USER,
    AUTH_MATRIX_ORG_MEMBER_USER,
    AUTH_MATRIX_ORG_OWNER_USER,
    AUTH_MATRIX_ORG_PROMOTER_USER,
    AUTH_MATRIX_ORG_STAFF_USER,
    CLAIMABLE_USER,
    EVENT_LEAGUE_STAFF_USER,
    LEAGUE_ADMIN_USER,
    LEAGUE_STAFF_USER,
    ORG_ADMIN_USER,
    ORG_MEMBER_USER,
    ORG_STAFF_USER,
    REGULAR_USER,
    STAFF_USER,
    USER_CLAIMER,
)
from tests.helpers.captain_removal_fixture import (
    CAPTAIN_REMOVAL_TOURNAMENT_NAME,
    populate_captain_removal_tournament,
)
from tests.helpers.knocked_out_roster_fixture import (
    KNOCKED_OUT_ROSTER_TOURNAMENT_NAME,
    populate_knocked_out_roster_tournament,
)
from tests.helpers.team_management_fixture import (
    CAPTAIN_TAKEOVER_TOURNAMENT_NAME,
    TEAM_MANAGEMENT_TOURNAMENT_NAME,
    populate_captain_takeover_tournament,
    populate_team_management_tournament,
)
from tests.helpers.tournament_config import TEST_KEY_TO_NAME, TEST_TOURNAMENTS
from tests.populate.bracket import (
    populate_bracket_placement_double,
    populate_bracket_placement_single,
    populate_bracket_unset_winner_tournament,
    populate_placement_reopen_conflict_tournament,
)
from tests.populate.shuffle_tie import populate_shuffle_tie_data
from tests.populate.team_history import (
    TEAM_HISTORY_KEY,
    TEAM_HISTORY_TOURNAMENT_NAME,
    populate_team_history_data,
)
from tests.populate.utils import (
    delete_event_signups,
    delete_events,
    ensure_org_user,
)
from tests.test_events_discord import discord_auth_failure
from tests.test_teamdraft import clear_teamdraft_redis
from tournament.models import Tournament
from tournament.serializers.tournament import TournamentSerializer
from user.models import ProfileClaimRequest
from user.serializers import UserSerializer

log = logging.getLogger(__name__)

# Seeded Events Test Org events that reset_events_data keeps; Demo Signup
# Event is a Weekly Inhouse occurrence, so the generated-event sweep would hit it.
SEEDED_RESET_KEEP_EVENTS: tuple[str, ...] = ("E2E Signup Event", "Demo Signup Event")

# Fixtures outside TEST_TOURNAMENTS, rebuilt by their own populate function.
RESET_FUNCTIONS: dict[str, Callable[..., Tournament]] = {
    "shuffle_tie_resolution": populate_shuffle_tie_data,
    "bracket_unset_winner": populate_bracket_unset_winner_tournament,
    "bracket_placement_single": populate_bracket_placement_single,
    "bracket_placement_double": populate_bracket_placement_double,
    "team_management": populate_team_management_tournament,
    "captain_takeover": populate_captain_takeover_tournament,
    "captain_removal": populate_captain_removal_tournament,
    "knocked_out_roster": populate_knocked_out_roster_tournament,
    "placement_reopen_conflict": populate_placement_reopen_conflict_tournament,
    TEAM_HISTORY_KEY: populate_team_history_data,
}

RESET_TOURNAMENT_NAMES: dict[str, str] = {
    "shuffle_tie_resolution": SHUFFLE_TIE_TOURNAMENT.name,
    "bracket_unset_winner": BRACKET_UNSET_WINNER_TOURNAMENT.name,
    "bracket_placement_single": BRACKET_PLACEMENT_SINGLE_TOURNAMENT.name,
    "bracket_placement_double": BRACKET_PLACEMENT_DOUBLE_TOURNAMENT.name,
    "team_management": TEAM_MANAGEMENT_TOURNAMENT_NAME,
    "captain_takeover": CAPTAIN_TAKEOVER_TOURNAMENT_NAME,
    "captain_removal": CAPTAIN_REMOVAL_TOURNAMENT_NAME,
    "knocked_out_roster": KNOCKED_OUT_ROSTER_TOURNAMENT_NAME,
    "placement_reopen_conflict": PLACEMENT_REOPEN_CONFLICT_TOURNAMENT.name,
    TEAM_HISTORY_KEY: TEAM_HISTORY_TOURNAMENT_NAME,
}


def tournament_name_for_key(key: str) -> str | None:
    """Tournament name for any key ``reset_tournament_by_key`` accepts."""
    return RESET_TOURNAMENT_NAMES.get(key) or TEST_KEY_TO_NAME.get(key)


def get_social_token(user, provider="discord"):
    try:
        social = user.social_auth.get(provider=provider)
    except UserSocialAuth.DoesNotExist:
        log.warning("Social Auth Doesn't exist")
        return None
    access_token = social.extra_data.get("access_token")

    # If provider supports refresh tokens:
    refresh_token = social.extra_data.get("refresh_token")
    expires_at = social.extra_data.get("expires")
    csrftoken = social.extra_data.get("csrftoken")
    sessionid = social.extra_data.get("sessionid")

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": expires_at,
        "csrftoken": csrftoken,
        "sessionid": sessionid,
    }


def create_social_auth(user):
    if not user.discordId:
        log.debug(
            f"User {user.username} has no discordId, skipping social auth creation"
        )
        return

    if user.social_auth.filter(provider="discord").exists():
        if user.social_auth.get(provider="discord").extra_data.get("sessionid"):
            log.debug(
                f"Social auth has extra data: {user.social_auth.get(provider='discord').extra_data}"
            )
            return

    log.debug(f"Getting or creating social auth for user {user.username}")
    social, created = UserSocialAuth.objects.update_or_create(
        user=user,
        provider="discord",
        defaults={
            "uid": user.discordId,
            "extra_data": {
                "access_token": "cypress",
                "refresh_token": "cypress",
                "expires": 9999999999,  # far future
                "sessionid": "cypress",
                "csrftoken": "cypress",
            },
        },
    )
    with transaction.atomic():
        log.debug("saving social auth")
        if created:
            social.save()
        user.save()


def createTestSuperUser() -> tuple[CustomUser, bool]:
    """
    Get or create admin test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=ADMIN_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=ADMIN_USER.pk,
        username=ADMIN_USER.username,
        discordId=ADMIN_USER.discord_id,
        discordUsername=ADMIN_USER.username,
        steamid=ADMIN_USER.get_steam_id_64(),
        is_staff=ADMIN_USER.is_staff,
        is_superuser=ADMIN_USER.is_superuser,
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


def createTestStaffUser() -> tuple[CustomUser, bool]:
    """
    Get or create staff test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=STAFF_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=STAFF_USER.pk,
        username=STAFF_USER.username,
        discordId=STAFF_USER.discord_id,
        discordUsername=STAFF_USER.username,
        steamid=STAFF_USER.get_steam_id_64(),
        is_staff=STAFF_USER.is_staff,
        is_superuser=STAFF_USER.is_superuser,
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


def createTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create regular test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=REGULAR_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=REGULAR_USER.pk,
        username=REGULAR_USER.username,
        discordId=REGULAR_USER.discord_id,
        discordUsername=REGULAR_USER.username,
        steamid=REGULAR_USER.get_steam_id_64(),
        is_staff=REGULAR_USER.is_staff,
        is_superuser=REGULAR_USER.is_superuser,
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


# Claimable user: HAS Steam ID, NO Discord ID, NO username (manually added by org)
# Reference: docs/testing/auth/fixtures.md
def createClaimableTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create claimable test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().

    - NO username (null) - uses steamid as unique identifier
    - NO Discord ID (cannot log in)
    - HAS Steam ID (the unique identifier for this profile)
    - HAS nickname (for display)

    This simulates a user manually added by an org admin with just their Steam ID.
    The claim feature allows a logged-in user to merge this profile into their own.
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=CLAIMABLE_USER.pk).first()
    if user:
        return user, False

    user = CustomUser(
        pk=CLAIMABLE_USER.pk,
        username=CLAIMABLE_USER.username,  # None
        discordId=CLAIMABLE_USER.discord_id,  # None
        discordUsername=None,
        steamid=CLAIMABLE_USER.get_steam_id_64(),
        nickname=CLAIMABLE_USER.nickname or "Claimable Profile",
    )
    user.set_unusable_password()
    user.save()

    # Do NOT create social auth - this user cannot log in
    return user, True


# User Claimer: Has Discord ID, NO Steam ID initially (will claim a profile with steamid)
# Reference: docs/testing/auth/fixtures.md
def createUserClaimerTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create user claimer test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().

    - HAS Discord ID (can log in)
    - NO Steam ID (will claim a profile that has one)
    - Used to test the claim/merge flow
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=USER_CLAIMER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=USER_CLAIMER.pk,
        username=USER_CLAIMER.username,
        discordId=USER_CLAIMER.discord_id,
        discordUsername=USER_CLAIMER.username,
        nickname=USER_CLAIMER.nickname or "User Claimer",
        steamid=USER_CLAIMER.get_steam_id_64(),  # None
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


# OrgAdmin: Organization administrator
def createOrgAdminTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create org admin test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=ORG_ADMIN_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=ORG_ADMIN_USER.pk,
        username=ORG_ADMIN_USER.username,
        discordId=ORG_ADMIN_USER.discord_id,
        discordUsername=ORG_ADMIN_USER.username,
        nickname=ORG_ADMIN_USER.nickname or "Org Admin Tester",
        steamid=ORG_ADMIN_USER.get_steam_id_64(),
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


# OrgMember: Plain organization member (in org.users, not admin/staff)
def createOrgMemberTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create org member test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    user = CustomUser.objects.filter(pk=ORG_MEMBER_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=ORG_MEMBER_USER.pk,
        username=ORG_MEMBER_USER.username,
        discordId=ORG_MEMBER_USER.discord_id,
        discordUsername=ORG_MEMBER_USER.username,
        nickname=ORG_MEMBER_USER.nickname or "Org Member Tester",
        steamid=ORG_MEMBER_USER.get_steam_id_64(),
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


# OrgStaff: Organization staff member
def createOrgStaffTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create org staff test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=ORG_STAFF_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=ORG_STAFF_USER.pk,
        username=ORG_STAFF_USER.username,
        discordId=ORG_STAFF_USER.discord_id,
        discordUsername=ORG_STAFF_USER.username,
        nickname=ORG_STAFF_USER.nickname or "Org Staff Tester",
        steamid=ORG_STAFF_USER.get_steam_id_64(),
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


# LeagueAdmin: League administrator
def createLeagueAdminTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create league admin test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=LEAGUE_ADMIN_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=LEAGUE_ADMIN_USER.pk,
        username=LEAGUE_ADMIN_USER.username,
        discordId=LEAGUE_ADMIN_USER.discord_id,
        discordUsername=LEAGUE_ADMIN_USER.username,
        nickname=LEAGUE_ADMIN_USER.nickname or "League Admin Tester",
        steamid=LEAGUE_ADMIN_USER.get_steam_id_64(),
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


# LeagueStaff: League staff member
def createLeagueStaffTestUser() -> tuple[CustomUser, bool]:
    """
    Get or create league staff test user.
    Uses PK from tests/data/users.py to match populate_test_auth_users().
    """
    assert isTestEnvironment()

    # Try to find by PK first (matches populated user)
    user = CustomUser.objects.filter(pk=LEAGUE_STAFF_USER.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=LEAGUE_STAFF_USER.pk,
        username=LEAGUE_STAFF_USER.username,
        discordId=LEAGUE_STAFF_USER.discord_id,
        discordUsername=LEAGUE_STAFF_USER.username,
        nickname=LEAGUE_STAFF_USER.nickname or "League Staff Tester",
        steamid=LEAGUE_STAFF_USER.get_steam_id_64(),
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


# Generic factory for auth-matrix role users. They all follow the same
# get-or-create-with-PK pattern, so we share one helper instead of
# copying five identical functions.
def _create_or_get_auth_matrix_user(user_data) -> tuple[CustomUser, bool]:
    assert isTestEnvironment()

    user = CustomUser.objects.filter(pk=user_data.pk).first()
    if user:
        create_social_auth(user)
        return user, False

    user = CustomUser(
        pk=user_data.pk,
        username=user_data.username,
        discordId=user_data.discord_id,
        discordUsername=user_data.username,
        nickname=user_data.nickname or user_data.username,
        steamid=user_data.get_steam_id_64(),
    )
    user.set_password("cypress")
    user.save()

    create_social_auth(user)
    return user, True


def createAuthMatrixOrgOwnerTestUser() -> tuple[CustomUser, bool]:
    return _create_or_get_auth_matrix_user(AUTH_MATRIX_ORG_OWNER_USER)


def createAuthMatrixOrgAdminTestUser() -> tuple[CustomUser, bool]:
    return _create_or_get_auth_matrix_user(AUTH_MATRIX_ORG_ADMIN_USER)


def createAuthMatrixOrgStaffTestUser() -> tuple[CustomUser, bool]:
    return _create_or_get_auth_matrix_user(AUTH_MATRIX_ORG_STAFF_USER)


def createAuthMatrixOrgMemberTestUser() -> tuple[CustomUser, bool]:
    return _create_or_get_auth_matrix_user(AUTH_MATRIX_ORG_MEMBER_USER)


def createAuthMatrixOrgPromoterTestUser() -> tuple[CustomUser, bool]:
    return _create_or_get_auth_matrix_user(AUTH_MATRIX_ORG_PROMOTER_USER)


def createAuthMatrixLeagueAdminTestUser() -> tuple[CustomUser, bool]:
    return _create_or_get_auth_matrix_user(AUTH_MATRIX_LEAGUE_ADMIN_USER)


def createAuthMatrixLeagueStaffTestUser() -> tuple[CustomUser, bool]:
    return _create_or_get_auth_matrix_user(AUTH_MATRIX_LEAGUE_STAFF_USER)


def return_tokens(user):
    tokens = get_social_token(user)
    log.debug(tokens)
    return Response({"social_tokens": tokens})


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_admin(request):
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createTestSuperUser()

    login(
        request, user, backend="django.contrib.auth.backends.ModelBackend"
    )  # attaches user to request + session middleware
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_staff(request):
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createTestStaffUser()
    login(
        request, user, backend="django.contrib.auth.backends.ModelBackend"
    )  # attaches user to request + session middleware
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_user(request):
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createTestUser()
    login(
        request, user, backend="django.contrib.auth.backends.ModelBackend"
    )  # attaches user to request + session middleware

    return return_tokens(user)


# Login as user claimer (has Discord, no Steam ID; claims claimable_profile)
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_user_claimer(request):
    """
    Login as user_claimer - for testing claim/merge flow.
    This user has no Steam ID and claims claimable_profile.
    Also ensures claimable_profile exists.
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    createClaimableTestUser()

    user, created = createUserClaimerTestUser()
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


# OrgAdmin login
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_org_admin(request):
    """Login as organization admin test user."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createOrgAdminTestUser()

    # Make this user an admin of org 1 (DTX) if not already

    org = Organization.objects.filter(pk=1).first()
    if org and user not in org.admins.all():
        org.admins.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


# OrgStaff login
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_org_staff(request):
    """Login as organization staff test user."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createOrgStaffTestUser()

    # Make this user staff of org 1 (DTX) if not already

    org = Organization.objects.filter(pk=1).first()
    if org and user not in org.staff.all():
        org.staff.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


# OrgMember login
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_org_member(request):
    """Login as plain organization member (in org.users, no admin/staff role)."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createOrgMemberTestUser()

    # Make this user a member (NOT admin or staff) of org 1 (DTX) by
    # ensuring an OrgUser row — that's the actual "member of org"
    # relationship; Organization.users isn't a field.

    org = Organization.objects.filter(pk=1).first()
    if org:
        ensure_org_user(user, org)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


# LeagueAdmin login
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_league_admin(request):
    """Login as league admin test user."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createLeagueAdminTestUser()

    # Make this user an admin of league 1 if not already
    league = League.objects.filter(pk=1).first()
    if league and user not in league.admins.all():
        league.admins.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


# LeagueStaff login
@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_league_staff(request):
    """Login as league staff test user."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, created = createLeagueStaffTestUser()

    # Make this user staff of league 1 if not already
    league = League.objects.filter(pk=1).first()
    if league and user not in league.staff.all():
        league.staff.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


# Auth-matrix role logins. Each ensures the user's org/league membership
# is present (idempotent) and returns the session cookies. They target
# AUTH_MATRIX_ORG (pk=8) and AUTH_MATRIX_LEAGUE (pk=9) — kept distinct
# from the DTX-scoped login_org_admin/staff/member/league_* fixtures so
# other suites can't mutate matrix state.


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_auth_matrix_org_owner(request: Request) -> Response:
    """Owner FK only — NOT in Organization.admins, so the matrix can
    verify that the owner-implies-admin cascade fires independently."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, _ = createAuthMatrixOrgOwnerTestUser()

    org = Organization.objects.filter(pk=AUTH_MATRIX_ORG_OWNER_USER.org_id).first()
    if org and org.owner != user:
        org.owner = user
        org.save()

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_auth_matrix_org_admin(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, _ = createAuthMatrixOrgAdminTestUser()

    org = Organization.objects.filter(pk=AUTH_MATRIX_ORG_ADMIN_USER.org_id).first()
    if org and user not in org.admins.all():
        org.admins.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_auth_matrix_org_staff(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, _ = createAuthMatrixOrgStaffTestUser()

    org = Organization.objects.filter(pk=AUTH_MATRIX_ORG_STAFF_USER.org_id).first()
    if org and user not in org.staff.all():
        org.staff.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_auth_matrix_org_member(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, _ = createAuthMatrixOrgMemberTestUser()

    org = Organization.objects.filter(pk=AUTH_MATRIX_ORG_MEMBER_USER.org_id).first()
    if org:
        ensure_org_user(user, org)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_auth_matrix_org_promoter(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, _ = createAuthMatrixOrgPromoterTestUser()
    org = Organization.objects.filter(pk=AUTH_MATRIX_ORG_PROMOTER_USER.org_id).first()
    if org:
        if user not in org.promoters.all():
            org.promoters.add(user)
            invalidate_obj(org)
        ensure_org_user(user, org)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_auth_matrix_league_admin(request):
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, _ = createAuthMatrixLeagueAdminTestUser()
    league = League.objects.filter(pk=AUTH_MATRIX_LEAGUE_ADMIN_USER.league_id).first()
    if league and user not in league.admins.all():
        league.admins.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_auth_matrix_league_staff(request):
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user, _ = createAuthMatrixLeagueStaffTestUser()
    league = League.objects.filter(pk=AUTH_MATRIX_LEAGUE_STAFF_USER.league_id).first()
    if league and user not in league.staff.all():
        league.staff.add(user)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_event_league_staff(request):
    """Login as event-league-staff test user (staff of league 7)."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user = CustomUser.objects.filter(pk=EVENT_LEAGUE_STAFF_USER.pk).first()
    if not user:
        return Response(
            {"detail": "Test user not populated. Run db::populate first."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return return_tokens(user)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_as_user(request):
    """
    TEST ONLY: Login as any user by primary key.

    Playwright fixtures call it to log in as specific users (e.g., captains).

    Request body:
        user_pk: int - Primary key of user to login as

    Returns:
        200: Success with user data
        400: Missing user_pk
        404: Not in test mode or user not found
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    user_pk = request.data.get("user_pk")
    if not user_pk:
        return Response(
            {"error": "user_pk is required"}, status=status.HTTP_400_BAD_REQUEST
        )

    try:
        user = CustomUser.objects.get(pk=user_pk)
    except CustomUser.DoesNotExist:
        return Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")

    return Response({"success": True, "user": UserSerializer(user).data})


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_as_discord_id(request):
    """
    Login as a user by their Discord ID (TEST ONLY).

    Returns 404 unless isTestEnvironment() passes.
    Discord IDs are stable across populate runs, unlike PKs.

    Request body:
        discord_id: str - The Discord ID of the user to login as

    Returns:
        200: Login successful with user data
        404: User not found
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    discord_id = request.data.get("discord_id")
    if not discord_id:
        return Response(
            {"error": "discord_id is required"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = CustomUser.objects.filter(discordId=discord_id).first()
    if not user:
        return Response(
            {"error": f"User with Discord ID {discord_id} not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")

    response = Response(
        {
            "success": True,
            "user": {
                "pk": user.pk,
                "username": user.username,
                "discordUsername": user.discordUsername,
                "discordId": user.discordId,
            },
        },
        status=status.HTTP_200_OK,
    )

    response["CookieSessionId"] = request.session.session_key
    response["CookieCsrfToken"] = request.META.get("CSRF_COOKIE", "")

    return response


@api_view(["GET"])
@permission_classes([AllowAny])
def get_tournament_by_key(request, key: str):
    """
    TEST ONLY: Get tournament by test config key.

    Playwright global setup and specs call it to fetch a tournament by config key.

    Path params:
        key: str - Test tournament config key (e.g., 'draft_captain_turn')

    Returns:
        200: Tournament data (never creates or resets it)
        404: Not in test mode, unknown key, or tournament not created yet
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    tournament_name = tournament_name_for_key(key)
    if not tournament_name:
        return Response(
            {"error": f"Unknown tournament key: {key}"},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        tournament = Tournament.objects.get(name=tournament_name)
    except Tournament.DoesNotExist:
        hint = (
            f"POST /api/tests/reset-tournament/{key}/ to create it."
            if key in RESET_FUNCTIONS
            else "Run populate_test_tournaments() first."
        )
        return Response(
            {"error": f"Tournament '{tournament_name}' not found. {hint}"},
            status=status.HTTP_404_NOT_FOUND,
        )

    return Response(TournamentSerializer(tournament).data)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_tournament_by_key(request, key: str):
    """
    TEST ONLY: Reset a tournament to its initial state by re-running its populate function.

    Path params:
        key: str - Test tournament config key (e.g., 'shuffle_tie_resolution')

    Returns:
        200: Tournament data after reset
        404: Not in test mode or unknown key
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    def clear_existing_draft_redis(name: str) -> None:
        draft = Draft.objects.filter(tournament__name=name).first()
        if draft is None:
            return
        captain_ids = list(
            draft.tournament.teams.exclude(captain__isnull=True).values_list(
                "captain_id", flat=True
            )
        )
        clear_teamdraft_redis(draft.pk, captain_ids)

    reset_fn = RESET_FUNCTIONS.get(key)
    if reset_fn:
        clear_existing_draft_redis(RESET_TOURNAMENT_NAMES[key])
        tournament = reset_fn(force=True)
        tournament = Tournament.objects.get(pk=tournament.pk)
        return Response(TournamentSerializer(tournament).data)

    # Generic reset: look up key in TEST_TOURNAMENTS configs
    config = next((c for c in TEST_TOURNAMENTS if c.key == key), None)
    if not config:
        return Response(
            {"error": f"No reset function or config for key: {key}"},
            status=status.HTTP_404_NOT_FOUND,
        )

    # Delete existing tournament with this name, then recreate
    clear_existing_draft_redis(config.name)
    Tournament.objects.filter(name=config.name).delete()
    tournament = config.create()
    tournament = Tournament.objects.get(pk=tournament.pk)
    return Response(TournamentSerializer(tournament).data)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def create_claimable_user(request):
    """
    TEST ONLY: Create a user without Discord or Steam ID that can be claimed.

    This endpoint is used by Playwright tests to test the "Claim Profile" feature.
    Creates a user with only username and nickname - no discordId or steamid.

    Request body (optional):
        username: str - Username for the user (default: generated)
        nickname: str - Nickname for the user (default: generated)

    Returns:
        200: Created user data
        404: Not in test mode
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    unique_id = str(uuid.uuid4())[:8]
    username = request.data.get("username", f"claimable_{unique_id}")
    nickname = request.data.get("nickname", f"Claimable User {unique_id}")

    user = CustomUser.objects.create(
        username=username,
        nickname=nickname,
        discordId=None,
        discordUsername=None,
        steamid=None,
    )
    user.set_unusable_password()
    user.save()

    return Response(
        {
            "success": True,
            "user": UserSerializer(user).data,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def get_user_org_membership(request, user_pk: int):
    """
    TEST ONLY: Get OrgUser and LeagueUser records for a user.

    This endpoint is used by Playwright tests to verify that adding a user
    to a tournament correctly creates OrgUser and LeagueUser records.

    Path params:
        user_pk: int - Primary key of the user

    Returns:
        200: User membership data including org_users and league_users
        404: Not in test mode or user not found
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    try:
        user = CustomUser.objects.get(pk=user_pk)
    except CustomUser.DoesNotExist:
        return Response(
            {"error": f"User with pk {user_pk} not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    org_users = (
        OrgUser.objects.nocache()
        .filter(user=user)
        .select_related("organization")
        .prefetch_related(game_mmrs_prefetch(fresh=True))
    )
    league_users = LeagueUser.objects.filter(user=user).select_related(
        "league", "org_user"
    )

    return Response(
        {
            "user": {
                "pk": user.pk,
                "username": user.username,
                "discordId": user.discordId,
            },
            "org_users": [
                {
                    "pk": ou.pk,
                    "organization_pk": ou.organization.pk,
                    "organization_name": ou.organization.name,
                    "mmr": get_org_mmr(ou, GameType.DOTA2),
                    "game_mmrs": {
                        str(game): mmr for game, mmr in get_org_mmrs(ou).items()
                    },
                }
                for ou in org_users
            ],
            "league_users": [
                {
                    "pk": lu.pk,
                    "league_pk": lu.league.pk,
                    "league_name": lu.league.name,
                    "org_user_pk": lu.org_user.pk,
                    "mmr": lu.mmr,
                }
                for lu in league_users
            ],
        }
    )


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_org_admin_team(request, org_pk: int):
    """
    TEST ONLY: Reset organization admin team to known state.

    Resets admins to only ORG_ADMIN_USER and staff to only ORG_STAFF_USER.
    Used by Playwright tests to ensure consistent state between test runs.
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    try:
        org = Organization.objects.get(pk=org_pk)
    except Organization.DoesNotExist:
        return Response(
            {"error": f"Organization with pk {org_pk} not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    # Reset admins to only ORG_ADMIN_USER
    org_admin = CustomUser.objects.filter(pk=ORG_ADMIN_USER.pk).first()
    org.admins.clear()
    if org_admin:
        org.admins.add(org_admin)

    # Reset staff to only ORG_STAFF_USER
    org_staff = CustomUser.objects.filter(pk=ORG_STAFF_USER.pk).first()
    org.staff.clear()
    if org_staff:
        org.staff.add(org_staff)

    # Invalidate cacheops cache — M2M .clear()/.add() may not auto-invalidate
    invalidate_obj(org)

    return Response(
        {
            "success": True,
            "admins": [{"pk": u.pk, "username": u.username} for u in org.admins.all()],
            "staff": [{"pk": u.pk, "username": u.username} for u in org.staff.all()],
        }
    )


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def create_claim_request(request):
    """
    TEST ONLY: Create a profile claim request for testing the admin claims flow.

    This endpoint creates a pending claim request that can be approved/rejected
    by an org admin in the Claims tab.

    Request body:
        organization_id: int - Organization ID for the claim request
        claimer_username: str (optional) - Username for claimer (default: generated)
        target_steamid: int (optional) - Steam ID for target profile (default: generated)
        target_nickname: str (optional) - Nickname for target profile

    Returns:
        201: Created claim request data
        404: Not in test mode or organization not found
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    organization_id = request.data.get("organization_id", 1)
    try:
        organization = Organization.objects.get(pk=organization_id)
    except Organization.DoesNotExist:
        return Response(
            {"error": f"Organization with pk {organization_id} not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    unique_id = str(uuid.uuid4())[:8]
    claimer_username = request.data.get("claimer_username", f"claimer_{unique_id}")
    target_steamid = request.data.get(
        "target_steamid", random.randint(76561198000000000, 76561198999999999)
    )
    target_nickname = request.data.get("target_nickname", f"Target Profile {unique_id}")

    # Create the claimer user (has Discord, no Steam)
    # Discord IDs are snowflakes (large integers)
    test_discord_id = str(random.randint(100000000000000000, 999999999999999999))
    claimer = CustomUser.objects.create(
        username=claimer_username,
        nickname=claimer_username,
        discordId=test_discord_id,
        discordUsername=claimer_username,
        steamid=None,
    )
    claimer.set_unusable_password()
    claimer.save()

    # Create the target user (has Steam, no Discord)
    target_user = CustomUser.objects.create(
        username=None,
        nickname=target_nickname,
        discordId=None,
        steamid=target_steamid,
    )
    target_user.set_unusable_password()
    target_user.save()

    claim_request = ProfileClaimRequest.objects.create(
        claimer=claimer,
        target_user=target_user,
        organization=organization,
        status=ProfileClaimRequest.Status.PENDING,
    )

    return Response(
        {
            "success": True,
            "claim_request": ProfileClaimRequestSerializer(claim_request).data,
        },
        status=status.HTTP_201_CREATED,
    )


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def kill_draft_websocket(request, draft_id):
    """
    TEST ONLY: Force-disconnect all WebSocket clients for a draft.

    Sends a force.disconnect message to the draft's channel group,
    causing all connected DraftConsumer instances to close with code 4012.
    Used by Playwright E2E tests to simulate server-initiated WS drops.

    Args:
        draft_id: The Draft primary key

    Returns:
        200: {"killed": True}
        404: Not in test environment
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    channel_layer = get_channel_layer()
    async_to_sync(channel_layer.group_send)(
        f"draft_{draft_id}",
        {"type": "force.disconnect"},
    )
    return Response({"killed": True})


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def generate_events(request):
    """
    TEST ONLY: Trigger event generation synchronously.

    Runs the same logic as the generate_upcoming_events Celery task, but
    synchronously so Playwright can create a repeater, trigger generation,
    and verify the event was created without waiting for the beat schedule.

    Returns:
        200: {"generated": <count>, "message": <task result string>}
        404: Not in test mode
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    # Call service layer directly (not the Celery task, which uses HTTP internal API).
    # This runs synchronously on the backend where Django ORM is available.

    repeaters = EventRepeater.objects.filter(is_active=True).select_related(
        "organization", "tournament_league", "created_by"
    )
    total = 0
    for repeater in repeaters:
        events = generate_events_for_repeater(repeater)
        total += len(events)
    result = f"Generated {total} events from {repeaters.count()} repeaters"
    return Response({"generated": True, "message": result})


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_events_data(request: Request) -> Response:
    """
    TEST ONLY: Reset events E2E data to clean state.

    Resets the E2E Signup Event to signups_open with no signups and deletes
    test-created repeaters, repeater-generated events and events named with
    E2E_TEMP_EVENT_PREFIX.
    Used by Playwright tests to ensure consistent state between test runs.
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    EVENTS_ORG_NAME = "Events Test Org"

    # Invalidate EventSignup cache — bulk deletes don't auto-invalidate cacheops
    invalidate_model(EventSignup)
    invalidate_model(Event)

    # Delete generated and temp events before the repeaters: deleting a
    # repeater nulls event_repeater, turning its events into one-offs.
    deleted_generated = 0
    for event in Event.objects.filter(
        Q(event_repeater__isnull=False) | Q(name__startswith=E2E_TEMP_EVENT_PREFIX),
        organization__name=EVENTS_ORG_NAME,
    ).exclude(name__in=SEEDED_RESET_KEEP_EVENTS):
        DiscordEventLog.objects.filter(discord_event__event=event).delete()
        DiscordEvent.objects.filter(event=event).delete()
        if event.tournament:
            event.tournament.delete()
        delete_events(Event.objects.filter(pk=event.pk))
        deleted_generated += 1

    # Delete repeaters created by tests (keep only the seeded "Weekly Inhouse")
    EventRepeater.objects.filter(
        organization__name=EVENTS_ORG_NAME,
    ).exclude(name="Weekly Inhouse").delete()

    # Reset the seeded E2E Signup Event to signups_open; it keeps no signups
    reset_count = 0
    try:
        signup_event = Event.objects.get(
            organization__name=EVENTS_ORG_NAME, name="E2E Signup Event"
        )
        signup_event.state = EventState.SIGNUPS_OPEN
        if signup_event.tournament:
            old_tournament = signup_event.tournament
            signup_event.tournament = None
            signup_event.save()
            old_tournament.delete()
        else:
            signup_event.save()
        delete_event_signups(signup_event)
        invalidate_obj(signup_event)
        reset_count += 1
    except Event.DoesNotExist:
        pass

    return Response(
        {
            "success": True,
            "reset_events": reset_count,
            "deleted_generated": deleted_generated,
        }
    )


@csrf_exempt
@api_view(["POST"])
def reset_events_demo(request):
    """TEST ONLY: Wipe ALL events, repeaters, signups, and tournaments for demo recording.

    Unlike reset_events_data which preserves fixtures, this removes everything
    so the demo starts with a completely clean org page.
    """
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    EVENTS_ORG_NAME = "Events Test Org"

    signups_deleted = EventSignup.objects.filter(
        event__organization__name=EVENTS_ORG_NAME
    ).delete()[0]

    tournament_pks = Event.objects.filter(
        organization__name=EVENTS_ORG_NAME, tournament__isnull=False
    ).values_list("tournament_id", flat=True)
    tournaments_deleted = Tournament.objects.filter(pk__in=tournament_pks).delete()[0]

    events_deleted = delete_events(
        Event.objects.filter(organization__name=EVENTS_ORG_NAME)
    )

    RepeaterSubscription.objects.filter(
        event_repeater__organization__name=EVENTS_ORG_NAME
    ).delete()

    repeaters_deleted = EventRepeater.objects.filter(
        organization__name=EVENTS_ORG_NAME
    ).delete()[0]

    return Response(
        {
            "success": True,
            "signups_deleted": signups_deleted,
            "events_deleted": events_deleted,
            "repeaters_deleted": repeaters_deleted,
            "tournaments_deleted": tournaments_deleted,
        }
    )


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def bulk_rsvp_for_event(request, event_pk):
    """TEST ONLY: Bulk RSVP multiple users for an event."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    event = Event.objects.get(pk=event_pk)
    user_pks = request.data.get("user_pks", [])
    results = []
    for pk in user_pks:
        try:
            user = CustomUser.objects.get(pk=pk)
            signup = process_rsvp(event, user, actor=SignupActor.system())
            results.append({"user_pk": pk, "status": signup.status})
        except (CustomUser.DoesNotExist, ValueError) as e:
            results.append({"user_pk": pk, "error": str(e)})
    return Response({"results": results, "count": len(results)})


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def sync_discord_events_test(request):
    """TEST ONLY: Trigger sync_discord_events synchronously."""
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)

    auth_failure = discord_auth_failure()
    if auth_failure is not None:
        return auth_failure
    result = sync_discord_events()
    return Response({"message": result})
