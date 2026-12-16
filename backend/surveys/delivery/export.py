import hashlib
import json
from datetime import datetime
from typing import Literal

from django.db import transaction
from pydantic import ValidationError
from rest_framework.exceptions import PermissionDenied

from common.safe_http.limits import MAX_REQUEST_BODY_BYTES
from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.safe_http.types import SafeHttpRequest
from org.api_connections.authority import (
    ConnectionAuthorityLost,
    assert_connection_authority,
)
from org.api_connections.crypto import CredentialError, open_credential
from org.api_connections.survey_capability import survey_export_available
from org.api_connections.types import SurveyPushConfig
from org.models import OrgApiConnection
from surveys.models import SurveyExport

BODY_LIMIT = MAX_REQUEST_BODY_BYTES


class ExportHold(ValueError):
    def __init__(self, code: str, lost: ConnectionAuthorityLost | None = None) -> None:
        self.code: str = code
        self.lost: ConnectionAuthorityLost | None = lost
        super().__init__(code)


def _prepare(row: SurveyExport, current: OrgApiConnection) -> SafeHttpRequest:
    if current.organization_id != row.destination_organization_id:
        raise ExportHold("destination_changed")
    try:
        origin = canonical_origin(current.outbound_base_url)
        config = SurveyPushConfig.model_validate(current.survey_push_config)
    except (InvalidOriginError, ValidationError):
        raise ExportHold("invalid_destination") from None
    remote_org = config.remote_organization_id or str(current.organization_id)
    path = config.path.replace("{org_id}", remote_org)
    if (origin, path, remote_org) != (
        row.destination_origin,
        row.destination_path,
        row.remote_organization_id,
    ):
        raise ExportHold("destination_changed")
    if current.config_version != row.config_version:
        raise ExportHold("configuration_changed")
    if (
        current.archived_at is not None
        or not current.enabled
        or not current.survey_push_enabled
    ):
        raise ExportHold("direction_disabled")
    try:
        assert_connection_authority(current, direction="survey_push")
    except ConnectionAuthorityLost as lost:
        raise ExportHold("authority_lost", lost) from None
    except PermissionDenied:
        raise ExportHold("authority_lost") from None
    if not survey_export_available():
        raise ExportHold("survey_writeback_unavailable")
    if current.outbound_auth == "api_key_field":
        raise ExportHold("invalid_config")
    credential = None
    if current.outbound_auth != "none":
        try:
            credential = open_credential(
                current.outbound_credential_ciphertext,
                org_id=current.organization_id,
                connection_id=current.pk,
                origin=origin,
            )
        except CredentialError:
            raise ExportHold("credential_invalid") from None
    encoded = json.dumps(
        row.payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    encoding: Literal["canonical", "canonical_ascii"] = "canonical"
    if hashlib.sha256(encoded).hexdigest() != row.payload_hash:
        # Earlier held intents retain their original encoding and hash.
        encoded = json.dumps(
            row.payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        if hashlib.sha256(encoded).hexdigest() != row.payload_hash:
            raise ExportHold("payload_hash_mismatch")
        encoding = "canonical_ascii"
    if len(encoded) > BODY_LIMIT:
        raise ExportHold("request_too_large")
    return SafeHttpRequest(
        url=origin + path,
        method="POST",
        body=row.payload,
        auth=current.outbound_auth,
        credential=credential,
        credential_origin=origin if credential else None,
        body_encoding=encoding,
        request_body_limit=BODY_LIMIT,
        idempotency_key=str(row.delivery_id),
    )


def _settle(row: SurveyExport, state: str, reason: str) -> None:
    row.state = state
    row.last_reason = reason
    row.lease_token = None
    row.lease_until = None
    row.save(
        update_fields=["state", "last_reason", "lease_token", "lease_until", "due_at"]
    )


def schedule_new_export(
    *, row: SurveyExport, connection: OrgApiConnection, now: datetime
) -> None:
    try:
        _prepare(row, connection)
    except ExportHold as hold:
        _settle(row, "held", hold.code)
        if hold.lost is not None:
            transaction.on_commit(hold.lost.cleanup)
    else:
        row.due_at = now
        _settle(row, "pending", "")
