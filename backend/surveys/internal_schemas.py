from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from surveys.schemas import MessagePurpose


class InternalBody(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SurveyClaimBinding(InternalBody):
    invitation_id: UUID
    purpose: MessagePurpose
    fence: UUID


class SurveyBatchBody(InternalBody):
    limit: Annotated[StrictInt, Field(ge=1, le=100)] = 100


class SurveyDMPlan(InternalBody):
    survey_id: UUID
    survey_claim: SurveyClaimBinding
    idempotency_key: str
    recipient_user_id: int
    organization_id: int
    discord_user_id: str | None
    content: str


ReconciliationState = Literal[
    "delivered", "skipped", "retry", "pending", "uncertain", "failed", "stale"
]


class SurveyDMReconciliation(InternalBody):
    state: ReconciliationState
    retry_at: datetime | None = None


class SurveyDMPlans(InternalBody):
    plans: tuple[SurveyDMPlan, ...]


class SurveyAuthorization(InternalBody):
    authorized: bool


class SurveyExportBatchBody(InternalBody):
    limit: Annotated[StrictInt, Field(ge=1, le=20)] = 20


class SurveyExportsDispatched(InternalBody):
    dispatched: int


class SurveyReconciled(InternalBody):
    reconciled: int
