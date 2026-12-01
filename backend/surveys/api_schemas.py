from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, StrictStr, model_validator

from surveys.schemas import (
    AnswerBody,
    Audience,
    QuestionnaireBody,
    SurveySchema,
    SurveyTiming,
)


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


class TemplatePublishBody(SurveySchema):
    questionnaire: QuestionnaireBody
    audience: Audience
    timing: SurveyTiming
    enabled: StrictBool = False
    default_selected: StrictBool = False
    export_connection_id: Annotated[StrictInt, Field(ge=1)] | None = None
    expected_version: Annotated[StrictInt, Field(ge=0)] | None = None
    semantic_change_ids: set[UUID] = Field(default_factory=set)


class TemplateArchiveBody(SurveySchema):
    expected_version: Annotated[StrictInt, Field(ge=0)]


class TemplateResult(SurveySchema):
    id: UUID
    version: int
    revision_id: UUID
    questionnaire: QuestionnaireBody
    audience: Audience
    timing: SurveyTiming
    enabled: bool
    default_selected: bool
    archived: bool
    export_connection_id: int | None
    edit_scope: Literal["future_instances"] = "future_instances"


class EventSelectionBody(SurveySchema):
    template_ids: list[UUID]

    @model_validator(mode="after")
    def unique_templates(self) -> Self:
        if len(set(self.template_ids)) != len(self.template_ids):
            raise ValueError("duplicate_selection")
        return self


class EventRevisionBody(SurveySchema):
    questionnaire: QuestionnaireBody
    expected_revision: UUID
    semantic_change_ids: set[UUID] = Field(default_factory=set)


class FutureInvitationsBody(SurveySchema):
    enabled: StrictBool


class SurveyInstanceResult(SurveySchema):
    id: UUID
    template_id: UUID
    event_name: str
    template_title: str
    revision_id: UUID
    questionnaire: QuestionnaireBody
    state: str
    selection_active: bool
    future_invitations: bool


class EventSurveysResult(SurveySchema):
    event_id: int
    template_ids: list[UUID]
    selection_editable: bool
    selection_lock_reason: Literal["delivery_started"] | None
    surveys: list[SurveyInstanceResult]


class ResponseRecord(SurveySchema):
    response_id: UUID
    revision_id: UUID
    questionnaire: QuestionnaireBody
    answers: dict[str, StrictStr | StrictInt | list[StrictStr]]
    event_name: str
    template_title: str


class SurveyResultsPage(SurveySchema):
    responses: list[ResponseRecord]
    next_cursor: UUID | None


class QuestionSummary(SurveySchema):
    question_id: UUID
    answered_count: int
    distribution: dict[str, int]


class RevisionSummary(SurveySchema):
    revision_id: UUID
    questionnaire: QuestionnaireBody
    response_count: int
    questions: list[QuestionSummary]


class SurveySummary(SurveySchema):
    response_count: int
    invitation_count: int
    completion_count: int
    invitation_states: dict[str, int]
    reminder_states: dict[str, int]
    export_states: dict[str, int]
    revisions: list[RevisionSummary]


class DeliveryRecord(SurveySchema):
    delivery_id: UUID
    connection_id: int
    config_version: int
    state: str
    reason: str


class SurveyDeliveriesPage(SurveySchema):
    deliveries: list[DeliveryRecord]
    next_cursor: UUID | None


class SurveyPageQuery(SurveySchema):
    cursor: UUID | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class SurveyEmpty(SurveySchema):
    pass


class SurveyMutationResult(SurveySchema):
    status: Literal["updated"] = "updated"


class SurveyError(SurveySchema):
    code: str


class SurveyApi(SurveySchema):
    draft_request: DraftRequest
    submit_request: SubmitRequest
    draft_result: DraftResult
    submission_result: SubmissionResult
    invitation_result: InvitationResult
    pending_result: list[InvitationResult]
    template_publish_body: TemplatePublishBody
    template_archive_body: TemplateArchiveBody
    template_result: TemplateResult
    template_list: list[TemplateResult]
    selection_body: EventSelectionBody
    event_result: EventSurveysResult
    instance_result: SurveyInstanceResult
    revision_body: EventRevisionBody
    future_invitations_body: FutureInvitationsBody
    results: SurveyResultsPage
    summary: SurveySummary
    deliveries: SurveyDeliveriesPage
    resume_body: ResumeSurveyExportBody
    page_query: SurveyPageQuery
    empty: SurveyEmpty
    mutation_result: SurveyMutationResult
    error: SurveyError
