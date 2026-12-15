from typing import Any, ClassVar
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import models

from common.safe_http.origin import canonical_origin
from surveys.schemas import QuestionnaireBody, SurveyDestination, SurveyTiming


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs: Any) -> int:
        fields = {self.model._meta.get_field(key).attname for key in kwargs}
        if fields & self.model.immutable_fields:
            raise ValidationError("immutable_survey_record")
        return super().update(**kwargs)

    def bulk_create(
        self, objs: list[models.Model], **kwargs: Any
    ) -> list[models.Model]:
        for obj in objs:
            obj.clean()
        if kwargs.get("update_conflicts"):
            raise ValidationError("immutable_survey_record")
        return super().bulk_create(objs, **kwargs)


class ImmutableRecord(models.Model):
    immutable_fields: ClassVar[frozenset[str]] = frozenset()
    objects = ImmutableQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        previous = type(self).objects.filter(pk=self.pk).first()
        if previous is not None and any(
            getattr(self, field) != getattr(previous, field)
            for field in self.immutable_fields
        ):
            raise ValidationError("immutable_survey_record")
        self.clean()
        super().save(*args, **kwargs)


class SurveyTemplate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("org.Organization", on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)
    default_selected = models.BooleanField(default=False)
    archived = models.BooleanField(default=False)
    audience = models.CharField(
        max_length=12,
        default="attendees",
        choices=[(v, v) for v in ("attendees", "staff", "both")],
    )
    timing = models.JSONField(default=dict)
    current_revision = models.ForeignKey(
        "surveys.SurveyRevision",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    export_connection = models.ForeignKey(
        "org.OrgApiConnection",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="survey_templates",
    )
    export_destination = models.JSONField(default=dict, blank=True)
    version = models.PositiveBigIntegerField(default=0)

    def clean(self) -> None:
        SurveyTiming.model_validate(self.timing)
        if self.export_connection_id:
            if self.export_connection.organization_id != self.organization_id:
                raise ValidationError("survey_connection_org_mismatch")
            destination = SurveyDestination.model_validate(self.export_destination)
            if (
                canonical_origin(self.export_connection.outbound_base_url)
                != destination.origin
            ):
                raise ValidationError("survey_destination_origin_mismatch")
        elif self.export_destination:
            raise ValidationError("survey_connection_required")
        if self.current_revision_id and self.current_revision.template_id != self.pk:
            raise ValidationError("survey_revision_owner_mismatch")

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)


class SurveyRevision(ImmutableRecord):
    immutable_fields = frozenset({"template_id", "survey_id", "body"})
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    template = models.ForeignKey(
        SurveyTemplate,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    survey = models.ForeignKey(
        "surveys.EventSurvey",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="revisions",
    )
    body = models.JSONField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(template__isnull=False, survey__isnull=True)
                    | models.Q(template__isnull=True, survey__isnull=False)
                ),
                name="survey_revision_one_owner",
            )
        ]

    def clean(self) -> None:
        self.body = QuestionnaireBody.model_validate(self.body).model_dump(mode="json")
