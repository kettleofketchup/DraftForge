import re
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    StringConstraints,
    model_validator,
)

from common.safe_http.origin import canonical_origin

Audience = Literal["attendees", "staff", "both"]
MessagePurpose = Literal["invitation", "reminder"]
AnswerMap = dict[str, str | int | list[str]]
Title = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=200),
]
Label = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=500),
]
Description = Annotated[str, StringConstraints(strict=True, max_length=2000)]


class SurveySchema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChoiceOption(SurveySchema):
    id: UUID
    label: Title


class SurveyQuestion(SurveySchema):
    id: UUID
    type: Literal[
        "short_text", "long_text", "single_choice", "multiple_choice", "rating"
    ]
    label: Label
    description: Description = ""
    required: StrictBool = False
    options: list[ChoiceOption] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def valid_options(self) -> Self:
        if self.type in {"single_choice", "multiple_choice"}:
            if len(self.options) < 2:
                raise ValueError("choice_options_required")
        elif self.options:
            raise ValueError("options_not_allowed")
        return self


class QuestionnaireBody(SurveySchema):
    title: Title
    description: Description = ""
    questions: list[SurveyQuestion] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        ids = [q.id for q in self.questions] + [
            o.id for q in self.questions for o in q.options
        ]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate_question_or_option_id")
        return self


class SurveyTiming(SurveySchema):
    delay_seconds: Annotated[StrictInt, Field(ge=0, le=2592000)] = 0
    window_seconds: Annotated[StrictInt, Field(ge=86400, le=7776000)] = 604800
    reminder_after_seconds: Annotated[StrictInt, Field(gt=0)] | None = 259200

    @model_validator(mode="after")
    def reminder_inside_window(self) -> Self:
        if (
            self.reminder_after_seconds is not None
            and self.reminder_after_seconds >= self.window_seconds
        ):
            raise ValueError("reminder_outside_window")
        return self


class SurveyDestination(SurveySchema):
    origin: Annotated[str, StringConstraints(strict=True, max_length=2048)]
    path: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=2048)]
    remote_organization_id: Annotated[
        str, StringConstraints(strict=True, pattern=r"^[1-9][0-9]{0,19}$")
    ]

    @model_validator(mode="after")
    def normalized_destination(self) -> Self:
        if canonical_origin(self.origin) != self.origin:
            raise ValueError("canonical_origin_required")
        if not re.fullmatch(
            r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+/?", self.path
        ) or self.remote_organization_id not in self.path.split("/"):
            raise ValueError("normalized_org_bound_path_required")
        return self


class EventContext(SurveySchema):
    id: StrictInt | None
    name: StrictStr


class SurveyContext(SurveySchema):
    id: UUID
    template_id: UUID
    title: StrictStr


class RevisionContext(SurveySchema):
    id: UUID
    questionnaire: QuestionnaireBody


class SurveyResponseEnvelope(SurveySchema):
    schema_version: Literal[1] = 1
    delivery_id: UUID
    response_id: UUID
    organization_id: StrictInt
    event: EventContext
    survey: SurveyContext
    revision: RevisionContext
    answers: dict[str, StrictStr | StrictInt | list[StrictStr]]


class AnswerBody(SurveySchema):
    answers: dict[str, StrictStr | StrictInt | list[StrictStr]]


def validate_answers(
    body: QuestionnaireBody, answers: object, *, partial: bool = False
) -> AnswerMap:
    parsed = AnswerBody(answers=answers).answers
    questions = {str(q.id): q for q in body.questions}
    if parsed.keys() - questions.keys():
        raise ValueError("unknown_question")
    for key, q in questions.items():
        if key not in parsed:
            if q.required and not partial:
                raise ValueError("required_answer_missing")
            continue
        answer = parsed[key]
        if q.type in {"short_text", "long_text"}:
            limit = 500 if q.type == "short_text" else 10000
            if (
                not isinstance(answer, str)
                or len(answer) > limit
                or (q.required and not partial and not answer.strip())
            ):
                raise ValueError("invalid_text_answer")
        elif q.type == "rating":
            if type(answer) is not int or not 1 <= answer <= 5:
                raise ValueError("invalid_rating")
        else:
            options = {str(o.id) for o in q.options}
            if q.type == "single_choice":
                if not isinstance(answer, str) or answer not in options:
                    raise ValueError("unknown_option")
            elif (
                not isinstance(answer, list)
                or len(set(answer)) != len(answer)
                or not set(answer) <= options
                or (q.required and not partial and not answer)
            ):
                raise ValueError("invalid_multiple_choice")
    return parsed
