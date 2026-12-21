"""Shared eligibility transport values; no model or evaluator dependencies."""

from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from events.eligibility_contract.reasons import (
    FixAction,
    FixKind,
    Reason,
    ReasonCode,
    Severity,
)


class _Payload(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class FixActionPayload(_Payload):
    kind: str
    url: str | None = None
    label: str | None = None
    channel_id: str | None = None
    user_id: int | None = None
    discord_user_id: str | None = None
    available_at: datetime | None = None

    def to_action(self) -> FixAction:
        values = self.model_dump()
        values["kind"] = FixKind(self.kind) if self.kind in FixKind else self.kind
        return FixAction(**values)


class ReasonPayload(_Payload):
    code: str
    severity: Severity
    rule: str
    message: str
    fix: FixActionPayload | None = None
    fixes: list[FixActionPayload] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def normalize_fixes(self) -> Self:
        if "fixes" not in self.model_fields_set and self.fix is not None:
            self.fixes = [self.fix]
        self.fix = self.fixes[0] if self.fixes else None
        return self

    @classmethod
    def from_reason(cls, reason: Reason) -> Self:
        return cls.model_validate(reason.as_dict())

    def to_reason(self) -> Reason:
        return Reason(
            code=ReasonCode(self.code) if self.code in ReasonCode else self.code,
            severity=Severity(self.severity),
            rule=self.rule,
            message=self.message,
            params=self.params.copy(),
            fixes=tuple(action.to_action() for action in self.fixes),
        )


class SignupRefusalPayload(_Payload):
    error: str
    reasons: list[ReasonPayload]


class EventPresentation(_Payload):
    event_id: int
    title: str
    url: str


class SignupEventPresentation(EventPresentation):
    """The event as the gateway bot sees it in a signup result."""

    # The ready check DMs a Ready button, so a signup reply is the reachability check.
    reachability_check: bool = False
    # The mandatory-confirmation line for a signup reply.
    confirmation_note: str | None = None


class EligibilityApi(_Payload):
    reason: ReasonPayload
    refusal: SignupRefusalPayload
    event: EventPresentation
