"""TEST ONLY: a signup held on a missing Friend ID, for the friend-id E2E spec."""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.test import TestCase
from django.utils import timezone as tz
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

from app.models import CustomUser, GameType
from common.utils import isTestEnvironment
from events.constants import EventState, SignupStatus
from events.models import Event, EventSignup
from events.signups.ledger import SignupActor
from events.signups.lifecycle import process_rsvp
from league.models import League
from org.membership import resolve_or_create_org_user
from org.models import Organization
from tests.data.leagues import EVENTS_LEAGUE
from tests.data.organizations import E2E_TEMP_EVENT_PREFIX, EVENTS_ORG
from tests.populate.events import populate_events_data
from tests.populate.organizations import populate_organizations_and_leagues
from tests.populate.signup_delivery import MEMBER_PK, STAFF_PK, populate_signup_delivery
from tests.populate.users import populate_test_auth_users
from user.models import PositionsModel

EVENT_NAME_PREFIX = f"{E2E_TEMP_EVENT_PREFIX}Friend ID "
# (pk, username, discordId)
PLAYERS: tuple[tuple[int, str, str], ...] = (
    (9450, "fid_staff_target", "880000000000094500"),
    (9451, "fid_self_target", "880000000000094501"),
)


def _fresh_player(pk: int, username: str, discord_id: str) -> CustomUser:
    CustomUser.objects.filter(Q(pk=pk) | Q(username=username)).delete()
    user = CustomUser(
        pk=pk,
        username=username,
        nickname=username,
        discordId=discord_id,
        positions=PositionsModel.objects.create(),
    )
    user.set_unusable_password()
    user.save()
    return user


def reset_signup_friend_id() -> dict[str, Any]:
    org = Organization.objects.get(name=EVENTS_ORG.name)
    league = League.objects.get(name=EVENTS_LEAGUE.name)
    Event.objects.filter(organization=org, name__startswith=EVENT_NAME_PREFIX).delete()
    with transaction.atomic():
        players = [_fresh_player(*row) for row in PLAYERS]
        name = f"{EVENT_NAME_PREFIX}{tz.now():%H%M%S%f}"
        event = Event.objects.create(
            organization=org,
            name=name,
            scheduled_at=tz.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            tournament_name=name,
            tournament_league=league,
            game_type=GameType.DOTA2,
            auto_approve=True,
            allow_user_signups=True,
            max_players=10,
            require_steam_id=True,
            require_mmr_verified=False,
            require_profile_complete=False,
        )
        signups = []
        for user in players:
            resolve_or_create_org_user(user, org)
            signups.append(process_rsvp(event, user, actor=SignupActor.system()))
    return {
        "event_id": event.pk,
        "org_id": org.pk,
        "staff_target": {"user_pk": players[0].pk, "signup_id": signups[0].pk},
        "self_target": {"user_pk": players[1].pk, "signup_id": signups[1].pk},
        "statuses": [s.status for s in signups],
    }


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def signup_friend_id_setup(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)
    return Response(reset_signup_friend_id())


class SignupFriendIdSetupTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        populate_test_auth_users(force=True)
        populate_events_data(force=True)

    def test_holds_both_players_on_a_missing_friend_id(self) -> None:
        reset_signup_friend_id()
        data = reset_signup_friend_id()
        self.assertEqual(data["statuses"], [SignupStatus.PENDING_APPROVAL] * 2)
        for key in ("staff_target", "self_target"):
            signup = EventSignup.objects.nocache().get(pk=data[key]["signup_id"])
            self.assertIn("steam_id_missing", signup.unmet_requirements)
            self.assertIsNone(signup.user.steam_account_id)
        self.assertEqual(
            Event.objects.filter(name__startswith=EVENT_NAME_PREFIX).count(), 1
        )

    def test_leaves_signup_delivery_users_alone(self) -> None:
        populate_signup_delivery()
        before = dict(
            CustomUser.objects.filter(pk__in=(STAFF_PK, MEMBER_PK)).values_list(
                "pk", "username"
            )
        )
        reset_signup_friend_id()
        after = dict(
            CustomUser.objects.filter(pk__in=(STAFF_PK, MEMBER_PK)).values_list(
                "pk", "username"
            )
        )
        self.assertEqual(len(before), 2)
        self.assertEqual(after, before)
