from uuid import UUID

from surveys.models import SurveyResponse
from surveys.schemas import (
    EventContext,
    QuestionnaireBody,
    RevisionContext,
    SurveyContext,
    SurveyResponseEnvelope,
    validate_answers,
)


def build_response_payload(
    response: SurveyResponse, *, delivery_id: UUID
) -> SurveyResponseEnvelope:
    body = QuestionnaireBody.model_validate(response.revision.body)
    return SurveyResponseEnvelope(
        delivery_id=delivery_id,
        response_id=response.pk,
        organization_id=response.survey.organization_id,
        event=EventContext(
            id=response.survey.historical_event_id, name=response.event_name
        ),
        survey=SurveyContext(
            id=response.survey_id,
            template_id=response.survey.template_id,
            title=response.template_title,
        ),
        revision=RevisionContext(id=response.revision_id, questionnaire=body),
        answers=validate_answers(body, response.answers),
    )
