from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, StrictStr

from surveys.schemas import AnswerBody, QuestionnaireBody, SurveySchema


class ResumeSurveyExportBody(SurveySchema):
    expected_config_version: Annotated[StrictInt, Field(ge=1)]


class DraftRequest(AnswerBody):
    revision_id: UUID


class SubmitRequest(DraftRequest):
    confirmed: StrictBool


class DraftResult(SurveySchema):
    revision_id: UUID
    answers: dict[str, StrictStr | StrictInt | list[StrictStr]]
    version: int


class SubmissionResult(SurveySchema):
    status: Literal["submitted", "already_submitted"]


class InvitationResult(SurveySchema):
    invitation_id: UUID
    event_name: str
    template_title: str
    revision_id: UUID
    questionnaire: QuestionnaireBody
    state: str
    closes_at: datetime | None
    submitted: bool
    can_respond: bool
    external_delivery_configured: bool
    draft: DraftResult | None
