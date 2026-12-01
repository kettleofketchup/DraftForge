from uuid import UUID

from django.db import transaction
from django.db.models import F
from django.http import Http404
from rest_framework.request import Request
from rest_framework.response import Response

from common.safe_http.origin import canonical_origin
from org.api_connections.types import SurveyPushConfig
from org.models import OrgApiConnection
from surveys.api_schemas import TemplateArchiveBody, TemplatePublishBody
from surveys.models import SurveyTemplate
from surveys.schemas import SurveyDestination
from surveys.serializers.admin import require_access, template_result
from surveys.services.templates import publish_template
from surveys.types import SurveyConflict
from surveys.views.common import empty_query, survey_endpoint
from surveys.views.respondent import private_response


def publish(
    *, request: Request, org_id: int, template_id: UUID | None
) -> SurveyTemplate:
    payload = TemplatePublishBody.model_validate(request.data)
    if template_id is not None and payload.expected_version is None:
        raise ValueError("expected_version_required")
    with transaction.atomic():
        if template_id is not None:
            updated = SurveyTemplate.objects.filter(
                pk=template_id,
                organization_id=org_id,
                version=payload.expected_version,
                archived=False,
            ).update(version=F("version"))
            if updated != 1:
                raise SurveyConflict("template_changed")
        template = publish_template(
            organization_id=org_id,
            actor=request.user,
            body=payload.questionnaire,
            audience=payload.audience,
            timing=payload.timing,
            template_id=template_id,
            semantic_change_ids=payload.semantic_change_ids,
        )
        template.enabled = payload.enabled
        template.default_selected = payload.default_selected
        template.export_connection_id = payload.export_connection_id
        template.export_destination = {}
        if payload.export_connection_id is not None:
            connection = OrgApiConnection.objects.filter(
                pk=payload.export_connection_id,
                organization_id=org_id,
                archived_at__isnull=True,
            ).first()
            if connection is None:
                raise ValueError("invalid_connection")
            config = SurveyPushConfig.model_validate(connection.survey_push_config)
            remote_org = config.remote_organization_id or str(org_id)
            template.export_destination = SurveyDestination(
                origin=canonical_origin(connection.outbound_base_url),
                path=config.path.replace("{org_id}", remote_org),
                remote_organization_id=remote_org,
            ).model_dump(mode="json")
        template.save()
        return template


@survey_endpoint(["GET", "POST"])
def templates(request: Request, org_id: int) -> Response:
    require_access(organization_id=org_id, actor=request.user, admin=True)
    empty_query(request)
    if request.method == "GET":
        return private_response(
            [
                template_result(row).model_dump(mode="json")
                for row in SurveyTemplate.objects.filter(organization_id=org_id)
                .select_related("current_revision")
                .order_by("pk")
            ]
        )
    template = publish(request=request, org_id=org_id, template_id=None)
    return private_response(
        template_result(template).model_dump(mode="json"), status=201
    )


@survey_endpoint(["GET", "PUT", "POST", "DELETE"])
def template_detail(request: Request, org_id: int, template_id: UUID) -> Response:
    require_access(organization_id=org_id, actor=request.user, admin=True)
    empty_query(request)
    template = (
        SurveyTemplate.objects.select_related("current_revision")
        .filter(pk=template_id, organization_id=org_id)
        .first()
    )
    if template is None:
        raise Http404
    if request.method == "DELETE":
        payload = TemplateArchiveBody.model_validate(request.data)
        if (
            SurveyTemplate.objects.filter(
                pk=template_id, organization_id=org_id, version=payload.expected_version
            ).update(
                archived=True,
                enabled=False,
                default_selected=False,
                version=F("version") + 1,
            )
            != 1
        ):
            raise SurveyConflict("template_changed")
        template.refresh_from_db()
    elif request.method != "GET":
        template = publish(request=request, org_id=org_id, template_id=template_id)
    return private_response(template_result(template).model_dump(mode="json"))
