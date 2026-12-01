from typing import Any
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import models


class EventSurveySelectionState(models.Model):
    event = models.OneToOneField(
        "events.Event", on_delete=models.CASCADE, primary_key=True
    )
    version = models.PositiveBigIntegerField(default=0)
    explicit_selection = models.BooleanField(default=False)
    delivery_started = models.BooleanField(default=False)


class EventSurveySelection(models.Model):
    event = models.ForeignKey("events.Event", on_delete=models.CASCADE)
    template = models.ForeignKey("surveys.SurveyTemplate", on_delete=models.PROTECT)
    selected = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "template"], name="survey_event_template_selection"
            )
        ]

    def clean(self) -> None:
        if self.event.organization_id != self.template.organization_id:
            raise ValidationError("survey_selection_org_mismatch")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)


class EventSurvey(models.Model):
    class State(models.TextChoices):
        WAITING = "waiting"
        SCHEDULED = "scheduled"
        OPEN = "open"
        PAUSED = "paused"
        CLOSED = "closed"
        CANCELLED = "cancelled"

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("org.Organization", on_delete=models.PROTECT)
    event = models.ForeignKey(
        "events.Event", null=True, blank=True, on_delete=models.SET_NULL
    )
    template = models.ForeignKey("surveys.SurveyTemplate", on_delete=models.PROTECT)
    historical_event_id = models.PositiveBigIntegerField(null=True, blank=True)
    event_name = models.CharField(max_length=255, default="")
    template_title = models.CharField(max_length=200, default="")
    current_revision = models.ForeignKey(
        "surveys.SurveyRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    audience = models.CharField(max_length=12, default="attendees")
    timing = models.JSONField(default=dict)
    export_connection = models.ForeignKey(
        "org.OrgApiConnection",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="event_surveys",
    )
    export_destination = models.JSONField(default=dict, blank=True)
    state = models.CharField(
        max_length=12, choices=State.choices, default=State.WAITING
    )
    state_version = models.PositiveBigIntegerField(default=0)
    selection_active = models.BooleanField(default=True)
    cohort_frozen = models.BooleanField(default=False)
    future_invitations = models.BooleanField(default=True)
    delay_remaining_seconds = models.PositiveIntegerField(null=True, blank=True)
    window_remaining_seconds = models.PositiveIntegerField(null=True, blank=True)
    reminder_remaining_seconds = models.PositiveIntegerField(null=True, blank=True)
    delivery_due_at = models.DateTimeField(null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)
    reminder_due_at = models.DateTimeField(null=True, blank=True)
    last_reconciled_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "template"], name="survey_event_template_instance"
            )
        ]
        indexes = [
            models.Index(
                fields=["state", "delivery_due_at"], name="survey_instance_due"
            )
        ]

    def clean(self) -> None:
        if self.template.organization_id != self.organization_id or (
            self.event_id and self.event.organization_id != self.organization_id
        ):
            raise ValidationError("survey_instance_org_mismatch")
        if self.current_revision_id and self.current_revision.survey_id != self.pk:
            raise ValidationError("survey_revision_owner_mismatch")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        if self.event_id and self.historical_event_id is None:
            self.historical_event_id = self.event_id
        super().save(*args, **kwargs)
