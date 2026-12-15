from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import models

from surveys.models.templates import ImmutableRecord


class SurveyExport(ImmutableRecord):
    immutable_fields = frozenset(
        {
            "response_id",
            "connection_id",
            "delivery_id",
            "payload",
            "payload_hash",
            "destination_organization_id",
            "destination_origin",
            "destination_path",
            "remote_organization_id",
        }
    )
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    response = models.ForeignKey("surveys.SurveyResponse", on_delete=models.PROTECT)
    connection = models.ForeignKey("org.OrgApiConnection", on_delete=models.PROTECT)
    delivery_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    payload = models.JSONField(default=dict)
    payload_hash = models.CharField(max_length=64, default="")
    destination_organization_id = models.PositiveBigIntegerField(default=0)
    destination_origin = models.CharField(max_length=2048, default="")
    destination_path = models.CharField(max_length=2048, default="")
    remote_organization_id = models.CharField(max_length=200, default="")
    config_version = models.PositiveBigIntegerField(default=1)
    state = models.CharField(max_length=16, default="held")
    last_reason = models.CharField(max_length=64, default="export_not_authorized")
    due_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    fence = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["response", "connection"],
                name="survey_export_response_connection",
            )
        ]
        indexes = [models.Index(fields=["state", "due_at"], name="survey_export_due")]

    def clean(self) -> None:
        if self.connection.organization_id != self.response.survey.organization_id:
            raise ValidationError("survey_connection_org_mismatch")
