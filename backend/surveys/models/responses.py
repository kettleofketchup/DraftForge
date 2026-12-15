from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import models

from surveys.models.templates import ImmutableRecord
from surveys.schemas import QuestionnaireBody, validate_answers


class SurveyResponse(ImmutableRecord):
    immutable_fields = frozenset(
        {"survey_id", "revision_id", "answers", "event_name", "template_title"}
    )
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    survey = models.ForeignKey("surveys.EventSurvey", on_delete=models.PROTECT)
    revision = models.ForeignKey("surveys.SurveyRevision", on_delete=models.PROTECT)
    answers = models.JSONField()
    event_name = models.CharField(max_length=255, default="")
    template_title = models.CharField(max_length=200, default="")

    def clean(self) -> None:
        if self.revision.survey_id != self.survey_id:
            raise ValidationError("survey_revision_owner_mismatch")
        self.answers = validate_answers(
            QuestionnaireBody.model_validate(self.revision.body), self.answers
        )
