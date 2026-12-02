from surveys.api_schemas import DeliveryRecord, ResponseRecord
from surveys.models import SurveyExport, SurveyResponse
from surveys.schemas import QuestionnaireBody

SAFE_REASONS = frozenset(
    {
        "",
        "export_not_authorized",
        "survey_writeback_unavailable",
        "direction_disabled",
        "authority_lost",
        "destination_changed",
        "configuration_changed",
        "invalid_destination",
        "invalid_config",
        "credential_invalid",
        "payload_hash_mismatch",
        "request_too_large",
        "auth_failed",
        "schema_rejected",
        "invalid_acknowledgement",
        "retries_exhausted",
        "network_failed",
        "deadline_exceeded",
        "dns_failed",
        "stale_fence",
        "survey_busy",
        "already_applied",
        "not_found",
        "delivery_unavailable",
    }
)


def safe_reason(reason: str) -> str:
    return reason if reason in SAFE_REASONS else "delivery_unavailable"


def response_record(row: SurveyResponse) -> ResponseRecord:
    return ResponseRecord(
        response_id=row.pk,
        revision_id=row.revision_id,
        questionnaire=QuestionnaireBody.model_validate(row.revision.body),
        answers=row.answers,
        event_name=row.event_name,
        template_title=row.template_title,
    )


def delivery_record(row: SurveyExport) -> DeliveryRecord:
    return DeliveryRecord(
        delivery_id=row.delivery_id,
        connection_id=row.connection_id,
        config_version=row.connection.config_version,
        state=row.state,
        reason=safe_reason(row.last_reason),
    )
