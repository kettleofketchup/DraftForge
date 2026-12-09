from uuid import UUID

from django.http import Http404
from django.utils.cache import add_never_cache_headers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from tournament.models import TeamState
from tournament.serializers.team_state import serialize_team_states
from tournament.services.recorded_scope import can_read_recorded_scope


@api_view(["GET"])
@permission_classes([AllowAny])
def team_state_detail(request: Request, state_id: UUID) -> Response:
    state = TeamState.objects.filter(pk=state_id).first()
    if state is None or not can_read_recorded_scope(request.user, state.scope):
        raise Http404
    data = serialize_team_states([state], request=request)
    response = Response({**data["states"][str(state.pk)], "people": data["people"]})
    add_never_cache_headers(response)
    return response
