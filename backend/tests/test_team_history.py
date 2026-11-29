"""Test endpoints for the immutable team history E2E specs (TEST=true only).

GET /api/tests/team-history/immutable-team-history/ returns the fixture's
stable IDs (tests.populate.team_history), building any missing part first.
POST .../reset/ rebuilds the parts named by the optional ``scope`` body field
(``draft`` or ``lineups``; both when omitted) through the supported services,
then returns the same lookup. Nothing here writes a state, checkpoint or
lineup directly.
"""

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

from common.utils import isTestEnvironment
from draft.models import Draft
from tests.populate.team_history import (
    SCOPE_DRAFT,
    SCOPES,
    TEAM_HISTORY_KEY,
    TEAM_HISTORY_RESTART_TOURNAMENT_NAME,
    TEAM_HISTORY_TOURNAMENT_NAME,
    populate_team_history_data,
    team_history_test_data,
)
from tests.test_teamdraft import clear_teamdraft_redis


def _not_found() -> Response:
    return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)


def _clear_draft_redis() -> None:
    for draft in Draft.objects.nocache().filter(
        tournament__name__in=(
            TEAM_HISTORY_TOURNAMENT_NAME,
            TEAM_HISTORY_RESTART_TOURNAMENT_NAME,
        )
    ):
        captain_ids = list(
            draft.tournament.teams.nocache()
            .exclude(captain__isnull=True)
            .values_list("captain_id", flat=True)
        )
        clear_teamdraft_redis(draft.pk, captain_ids)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def team_history_data(request: Request, key: str) -> Response:
    if not isTestEnvironment(request) or key != TEAM_HISTORY_KEY:
        return _not_found()
    populate_team_history_data(force=False)
    return Response(team_history_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_team_history(request: Request, key: str) -> Response:
    if not isTestEnvironment(request) or key != TEAM_HISTORY_KEY:
        return _not_found()
    scope = request.data.get("scope")
    if scope is not None and scope not in SCOPES:
        return Response(
            {"error": f"Unknown scope: {scope}"}, status=status.HTTP_400_BAD_REQUEST
        )
    scopes = SCOPES if scope is None else frozenset({scope})
    if SCOPE_DRAFT in scopes:
        _clear_draft_redis()
    populate_team_history_data(force=True, scopes=scopes)
    return Response(team_history_test_data())
