from typing import Any
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from surveys.schemas import QuestionnaireBody, validate_answers


class SurveyInvitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    survey = models.ForeignKey("surveys.EventSurvey", on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    submitted = models.BooleanField(default=False)
    suppressed = models.BooleanField(default=False)
    invitation_state = models.CharField(max_length=16, default="pending")
    reminder_state = models.CharField(max_length=16, default="pending")
    invitation_lease_token = models.UUIDField(null=True, blank=True)
    invitation_lease_until = models.DateTimeField(null=True, blank=True)
    invitation_fence = models.PositiveBigIntegerField(default=0)
    reminder_lease_token = models.UUIDField(null=True, blank=True)
    reminder_lease_until = models.DateTimeField(null=True, blank=True)
    reminder_fence = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["survey", "user"], name="survey_invitation_person"
            )
        ]


class SurveyDraft(models.Model):
    invitation = models.OneToOneField(
        SurveyInvitation, on_delete=models.CASCADE, primary_key=True
    )
    revision = models.ForeignKey("surveys.SurveyRevision", on_delete=models.PROTECT)
    answers = models.JSONField(default=dict)
    version = models.PositiveBigIntegerField(default=0)

    def clean(self) -> None:
        if self.revision.survey_id != self.invitation.survey_id:
            raise ValidationError("survey_revision_owner_mismatch")
        self.answers = validate_answers(
            QuestionnaireBody.model_validate(self.revision.body),
            self.answers,
            partial=True,
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)
