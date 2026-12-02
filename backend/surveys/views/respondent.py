from uuid import UUID

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from surveys.api_schemas import DraftRequest, SubmitRequest
from surveys.models import SurveyInvitation
from surveys.serializers.respondent import invitation_result
from surveys.services.submissions import (
    can_respond,
    owned_invitation,
    save_draft,
    submit_response,
)
from surveys.types import SurveyConflict


def private_response(data: object, *, status: int = 200) -> Response:
    response = Response(data, status=status)
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def pending_surveys(request: Request) -> Response:
    now = timezone.now()
    invitations = SurveyInvitation.objects.filter(
        user_id=request.user.pk,
        submitted=False,
        suppressed=False,
        survey__state="open",
        survey__selection_active=True,
        survey__closes_at__gt=now,
    ).select_related("survey__current_revision", "survey__template")
    return private_response(
        [
            invitation_result(invitation, now=now).model_dump(mode="json")
            for invitation in invitations
            if can_respond(invitation, now=now)
        ]
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def invitation_detail(request: Request, invitation_id: UUID) -> Response:
    invitation = owned_invitation(invitation_id=invitation_id, actor=request.user)
    return private_response(
        invitation_result(invitation, now=timezone.now()).model_dump(mode="json")
    )


@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def invitation_draft(request: Request, invitation_id: UUID) -> Response:
    owned_invitation(invitation_id=invitation_id, actor=request.user)
    try:
        payload = DraftRequest.model_validate(request.data)
        result = save_draft(
            invitation_id=invitation_id,
            actor=request.user,
            now=timezone.now(),
            **payload.model_dump(),
        )
    except SurveyConflict as error:
        return private_response({"code": str(error)}, status=409)
    except ValueError:
        return private_response({"code": "survey_invalid_answers"}, status=400)
    return private_response(result.model_dump(mode="json"))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def invitation_submit(request: Request, invitation_id: UUID) -> Response:
    owned_invitation(invitation_id=invitation_id, actor=request.user)
    try:
        payload = SubmitRequest.model_validate(request.data)
        result = submit_response(
            invitation_id=invitation_id,
            actor=request.user,
            now=timezone.now(),
            **payload.model_dump(),
        )
    except SurveyConflict as error:
        return private_response({"code": str(error)}, status=409)
    except ValueError:
        return private_response({"code": "survey_invalid_answers"}, status=400)
    return private_response(result.model_dump(mode="json"))
