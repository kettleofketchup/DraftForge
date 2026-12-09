from pydantic import ValidationError
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from draft.catalogs.registry import get_registry
from draft.catalogs.schemas import OptionsQuery


@api_view(["GET"])
@permission_classes([AllowAny])
def supported_options(request: Request) -> Response:
    try:
        query = OptionsQuery.model_validate(
            {"game_type": request.query_params.getlist("game_type")}
        )
    except ValidationError:
        return Response(
            {"game_type": ["Supply exactly one supported integer game type (1 or 2)."]},
            status=400,
        )
    return Response(get_registry().options(query.game_type).model_dump(mode="json"))
