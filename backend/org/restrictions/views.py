from __future__ import annotations

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from org.feature_errors import require_org_staff
from org.models import Organization, OrgUser
from org.models_restrictions import MemberRsvpRestriction
from org.restrictions.serializers import (
    AddRestrictionSerializer,
    active_summary,
    restriction_rows,
)
from org.restrictions.services import (
    RestrictionActive,
    RestrictionInactive,
    add_restriction,
    lift_restriction,
)


def _staff_org(request: Request, org_id: int) -> Organization:
    org = get_object_or_404(Organization, pk=org_id)
    require_org_staff(request.user, org, None)
    return org


def _member(org: Organization, user_id: int) -> OrgUser:
    return get_object_or_404(
        OrgUser.objects.nocache(), organization=org, user_id=user_id
    )


def _history(org_user: OrgUser) -> list[MemberRsvpRestriction]:
    return list(
        MemberRsvpRestriction.objects.nocache()
        .filter(org_user=org_user)
        .select_related("org_user")
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def org_rsvp_restrictions(request: Request, org_id: int) -> Response:
    """Active restrictions in the org, for staff badges."""
    org = _staff_org(request, org_id)
    rows = (
        MemberRsvpRestriction.objects.nocache()
        .filter(org_user__organization=org)
        .active(timezone.now())
        .select_related("org_user")
    )
    return Response([active_summary(row) for row in rows])


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
@permission_classes([AllowAny])
def member_rsvp_restrictions(request: Request, org_id: int, user_id: int) -> Response:
    org = _staff_org(request, org_id)
    org_user = _member(org, user_id)
    if request.method == "POST":
        body = AddRestrictionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            row = add_restriction(
                org_user,
                actor=request.user,
                reason=body.validated_data["reason"],
                expires_at=body.validated_data.get("expires_at"),
            )
        except RestrictionActive:
            return Response(
                {
                    "code": "restriction_active",
                    "detail": "This member already has an active restriction.",
                },
                status=status.HTTP_409_CONFLICT,
            )
        row.org_user = org_user
        return Response(
            restriction_rows([row], timezone.now())[0],
            status=status.HTTP_201_CREATED,
        )
    now = timezone.now()
    history = restriction_rows(_history(org_user), now)
    active = next((row for row in history if row["active"]), None)
    return Response({"active": active, "history": history})


@api_view(["POST"])
@permission_classes([AllowAny])
def lift_member_rsvp_restriction(
    request: Request, org_id: int, user_id: int, restriction_id: int
) -> Response:
    org = _staff_org(request, org_id)
    org_user = _member(org, user_id)
    row = get_object_or_404(
        MemberRsvpRestriction.objects.nocache(), pk=restriction_id, org_user=org_user
    )
    try:
        lifted = lift_restriction(row, actor=request.user)
    except RestrictionInactive:
        return Response(
            {
                "code": "restriction_inactive",
                "detail": "This restriction is already lifted or expired.",
            },
            status=status.HTTP_409_CONFLICT,
        )
    lifted.org_user = org_user
    return Response(restriction_rows([lifted], timezone.now())[0])
