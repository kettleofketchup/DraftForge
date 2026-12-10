from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from common.safe_http.limits import MAX_REQUEST_BODY_BYTES, REQUEST_BODY_BYTES


class SafeHttpRecord(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, hide_input_in_errors=True
    )


class CredentialField(SafeHttpRecord):
    location: Literal["query", "body"]
    key: Annotated[str, Field(min_length=1, max_length=128)]


class SafeHttpRequest(SafeHttpRecord):
    url: str = Field(repr=False)
    method: Literal["GET", "POST"] = "GET"
    query: dict[str, JsonValue] = Field(default_factory=dict, repr=False)
    body: dict[str, JsonValue] | None = Field(default=None, repr=False)
    auth: Literal["none", "bearer", "api_key_header", "api_key_field"] = "none"
    credential: str | None = Field(default=None, repr=False)
    credential_origin: str | None = Field(default=None, repr=False)
    credential_field: CredentialField | None = None
    request_body_limit: Annotated[int, Field(ge=1, le=MAX_REQUEST_BODY_BYTES)] = (
        REQUEST_BODY_BYTES
    )
    body_encoding: Literal["compact", "canonical", "canonical_ascii"] = "compact"
    idempotency_key: (
        Annotated[
            str,
            Field(
                pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
            ),
        ]
        | None
    ) = None


class SafeHttpResponse(SafeHttpRecord):
    status: int
    data: JsonValue = Field(repr=False)
    bytes_received: int


class SafeHttpRawResponse(SafeHttpRecord):
    status: int
    body: bytes = Field(repr=False)
    retry_after: str | None = None
