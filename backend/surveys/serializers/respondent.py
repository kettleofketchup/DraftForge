from datetime import datetime

from surveys.api_schemas import DraftResult, InvitationResult
from surveys.models import SurveyDraft, SurveyInvitation
from surveys.schemas import QuestionnaireBody
from surveys.services.submissions import can_respond


def invitation_result(
    invitation: SurveyInvitation, *, now: datetime
) -> InvitationResult:
    survey = invitation.survey
    draft = SurveyDraft.objects.filter(invitation=invitation).first()
    return InvitationResult(
        invitation_id=invitation.pk,
        event_name=survey.event_name,
        template_title=survey.template_title,
        revision_id=survey.current_revision_id,
        questionnaire=QuestionnaireBody.model_validate(survey.current_revision.body),
        state=survey.state,
        closes_at=survey.closes_at,
        submitted=invitation.submitted,
        can_respond=can_respond(invitation, now=now),
        external_delivery_configured=survey.template.export_connection_id is not None,
        draft=DraftResult(
            revision_id=draft.revision_id, answers=draft.answers, version=draft.version
        )
        if draft
        else None,
    )
