import hashlib
import json
from uuid import UUID, uuid4

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from org.models import OrgApiConnection
from surveys.delivery.export import schedule_new_export
from surveys.delivery.wire import build_response_payload
from surveys.models import SurveyExport, SurveyResponse
from surveys.schemas import SurveyDestination


@transaction.atomic
def queue_response_export(*, response_id: UUID, connection_id: int) -> UUID:
    # A write before reading also serializes duplicate enqueue on SQLite.
    if not OrgApiConnection.objects.filter(pk=connection_id).update(
        config_version=F("config_version")
    ):
        raise ValidationError("survey_connection_missing")
    existing = SurveyExport.objects.filter(
        response_id=response_id, connection_id=connection_id
    ).first()
    if existing is not None:
        return existing.delivery_id
    response = SurveyResponse.objects.select_related(
        "survey__template", "revision"
    ).get(pk=response_id)
    template = response.survey.template
    connection = OrgApiConnection.objects.get(pk=connection_id)
    if (
        template.export_connection_id != connection_id
        or connection.organization_id != response.survey.organization_id
    ):
        raise ValidationError("survey_connection_binding_mismatch")
    destination = SurveyDestination.model_validate(template.export_destination)
    delivery_id = uuid4()
    payload = build_response_payload(response, delivery_id=delivery_id).model_dump(
        mode="json"
    )
    payload_hash = hashlib.sha256(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    row = SurveyExport.objects.create(
        response=response,
        connection=connection,
        delivery_id=delivery_id,
        payload=payload,
        payload_hash=payload_hash,
        destination_organization_id=response.survey.organization_id,
        destination_origin=destination.origin,
        destination_path=destination.path,
        remote_organization_id=destination.remote_organization_id,
        config_version=connection.config_version,
    )
    schedule_new_export(row=row, connection=connection, now=timezone.now())
    return delivery_id
