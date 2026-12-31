from django.shortcuts import get_object_or_404
from pydantic import ValidationError
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from org.feature_errors import require_org_admin
from org.models import Organization
from org.theme.schemas import (
    OrgThemeConfig,
    OrgThemeFields,
    OrgThemeResponse,
    OrgThemeUpdate,
)
from org.theme.service import clear_org_theme, get_org_theme, set_org_theme

_COLOR_MESSAGE = "Use a colour like #1a2b3c."
FIELD_MESSAGES: dict[str, str] = {
    "base": "Choose a theme from the list.",
    "primary": _COLOR_MESSAGE,
    "accent": _COLOR_MESSAGE,
    "background_tint": _COLOR_MESSAGE,
    "radius": "Choose a corner style from the list.",
    "heading_font": "Choose a heading font from the list.",
}


def _invalid_theme(exc: ValidationError) -> Response:
    """Never repeats the request: unknown keys are caller input too."""
    errors: dict[str, str] = {}
    for error in exc.errors(include_url=False, include_context=False):
        field = str(error["loc"][0]) if error["loc"] else None
        if field is None:
            errors["non_field_errors"] = "Send the theme settings as an object."
        elif field in OrgThemeFields.model_fields:
            errors[field] = FIELD_MESSAGES[field]
        else:
            errors["non_field_errors"] = "Unknown theme setting."
    return Response(
        {
            "error": "Some theme settings are not valid.",
            "code": "invalid_theme",
            "errors": errors,
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


def _theme_response(org: Organization, theme: OrgThemeConfig | None) -> Response:
    body = OrgThemeResponse(organization_pk=org.pk, theme=theme)
    return Response(body.model_dump(mode="json"))


@api_view(["GET", "PUT", "DELETE"])
@parser_classes([JSONParser])
@permission_classes([AllowAny])
def org_theme_view(request: Request, org_id: int) -> Response:
    org = get_object_or_404(Organization, pk=org_id)
    if request.method == "GET":
        return _theme_response(org, get_org_theme(org.pk))

    require_org_admin(request.user, org, None)
    if request.method == "DELETE":
        clear_org_theme(org, actor=request.user)
        return _theme_response(org, None)
    try:
        update = OrgThemeUpdate.model_validate(request.data)
    except ValidationError as exc:
        return _invalid_theme(exc)
    return _theme_response(org, set_org_theme(org, actor=request.user, config=update))
