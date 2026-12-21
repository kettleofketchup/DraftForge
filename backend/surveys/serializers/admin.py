from django.http import Http404

from app.models import CustomUser
from org.models import Organization
from org.permissions import has_org_admin_access, has_org_staff_access
from surveys.api_schemas import SurveyInstanceResult, TemplateResult
from surveys.models import EventSurvey, SurveyTemplate
from surveys.schemas import QuestionnaireBody, SurveyTiming


def require_access(
    *, organization_id: int, actor: CustomUser, admin: bool = False
) -> Organization:
    organization = Organization.objects.nocache().filter(pk=organization_id).first()
    check = has_org_admin_access if admin else has_org_staff_access
    if organization is None or not actor.is_active or not check(actor, organization):
        raise Http404
    return organization


def template_result(template: SurveyTemplate) -> TemplateResult:
    return TemplateResult(
        id=template.pk,
        version=template.version,
        revision_id=template.current_revision_id,
        questionnaire=QuestionnaireBody.model_validate(template.current_revision.body),
        audience=template.audience,
        timing=SurveyTiming.model_validate(template.timing),
        enabled=template.enabled,
        default_selected=template.default_selected,
        archived=template.archived,
        export_connection_id=template.export_connection_id,
    )


def instance_result(survey: EventSurvey) -> SurveyInstanceResult:
    return SurveyInstanceResult(
        id=survey.pk,
        template_id=survey.template_id,
        event_name=survey.event_name,
        template_title=survey.template_title,
        revision_id=survey.current_revision_id,
        questionnaire=QuestionnaireBody.model_validate(survey.current_revision.body),
        state=survey.state,
        selection_active=survey.selection_active,
        future_invitations=survey.future_invitations,
    )
