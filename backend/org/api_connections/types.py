import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Literal, NoReturn, Protocol, Self
from urllib.parse import unquote, urlsplit
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from common.game import GameType
from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.safe_http.types import CredentialField
from org.api_connections.limits import PATH_LENGTH, PATH_SEGMENTS, TEMPLATE_LEAVES

CREDENTIAL = "{{credential}}"
PLACEHOLDERS = frozenset(
    {
        "{{org.id}}",
        "{{game_type}}",
        "{{players.steam_account_ids}}",
        "{{players.steam64_ids}}",
        "{{players.discord_ids}}",
        "{{player.steam_account_id}}",
        "{{player.steam64}}",
        "{{player.discord_id}}",
        "{{page}}",
        "{{cursor}}",
        "{{page_size}}",
    }
)
SENSITIVE_KEYS = frozenset(
    {
        "apikey",
        "key",
        "token",
        "accesstoken",
        "secret",
        "password",
        "auth",
        "authorization",
        "signature",
        "sig",
    }
)
_MESSAGES = {
    "invalid_config": "invalid connection configuration",
    "secret_like_literal": "secret-like keys must use the credential slot",
    "config_too_large": "connection configuration is too large",
}


def reject(code: str = "invalid_config") -> NoReturn:
    raise PydanticCustomError(code, _MESSAGES[code])


_SEGMENT = r"(?:[A-Za-z_][A-Za-z0-9_-]*|[0-9]+)"
_DOT_PATH = rf"{_SEGMENT}(?:\.{_SEGMENT}){{0,{PATH_SEGMENTS - 1}}}"

DotPath = Annotated[
    str, StringConstraints(max_length=PATH_LENGTH, pattern=rf"^{_DOT_PATH}$")
]
OptionalDotPath = Annotated[
    str, StringConstraints(max_length=PATH_LENGTH, pattern=rf"^(?:{_DOT_PATH})?$")
]


def _request_path(path: str) -> str:
    if not path.startswith("/") or path.startswith("//"):
        reject()
    decoded = unquote(path.replace("{org_id}", "1").replace("{game_type}", "1"))
    if (
        any(c in decoded for c in "{}\\?#")
        or any(ord(c) <= 32 or ord(c) == 127 for c in decoded)
        or decoded.startswith("//")
        or any(part in (".", "..") for part in decoded.split("/"))
    ):
        reject()
    return path


RequestPath = Annotated[
    str, StringConstraints(max_length=2048), AfterValidator(_request_path)
]
TemplateKey = Annotated[str, StringConstraints(max_length=128, pattern=r"^[^{}]*$")]
JsonScalar = str | int | float | bool | None


def _is_sensitive(key: str) -> bool:
    return re.sub(r"[-_]", "", key).lower() in SENSITIVE_KEYS


def _no_secret_literals(value: object) -> object:
    # Before validation, so a secret-like literal is reported even beside other errors.
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str) and _is_sensitive(key) and child != CREDENTIAL:
                reject("secret_like_literal")
            _no_secret_literals(child)
    elif isinstance(value, list):
        for child in value:
            _no_secret_literals(child)
    return value


def _check_template(value: JsonValue, *, top: bool = False) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if "{" in key or "}" in key:
                reject()
            _check_template(child)
    elif isinstance(value, list):
        for child in value:
            _check_template(child)
    elif isinstance(value, str):
        if value == CREDENTIAL:
            # Top-level slots are matched to credential_field by the request model.
            if not top:
                reject()
        elif ("{{" in value or "}}" in value) and value not in PLACEHOLDERS:
            reject()


def _template_map[T](values: dict[str, T]) -> dict[str, T]:
    for child in values.values():
        _check_template(child, top=True)
    return values


QueryTemplate = Annotated[
    dict[TemplateKey, JsonScalar],
    BeforeValidator(_no_secret_literals),
    AfterValidator(_template_map),
]
BodyTemplate = Annotated[
    dict[TemplateKey, JsonValue],
    BeforeValidator(_no_secret_literals),
    AfterValidator(_template_map),
]


def template_leaves(value: JsonValue) -> int:
    if isinstance(value, dict):
        return sum(template_leaves(child) for child in value.values())
    if isinstance(value, list):
        return sum(template_leaves(child) for child in value)
    return 1


class ConfigRecord(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, hide_input_in_errors=True
    )


class ResponseMapping(ConfigRecord):
    list_path: OptionalDotPath = ""
    player_id_path: DotPath = "id"
    player_id_type: Literal["steam_account_id", "steam64", "discord_id"] = (
        "steam_account_id"
    )
    mmr_path: DotPath = "mmr"


class PaginationConfig(ConfigRecord):
    kind: Literal["none", "page", "cursor"] = "none"
    start: Annotated[int, Field(ge=0, le=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=500)] = 500
    has_more_path: DotPath | None = None
    next_cursor_path: DotPath | None = None

    @model_validator(mode="after")
    def _cursor_needs_next_path(self) -> Self:
        if self.kind == "cursor" and self.next_cursor_path is None:
            reject()
        return self


def _check_credential_slot(
    query: dict[str, JsonScalar],
    body: dict[str, JsonValue] | None,
    field: CredentialField | None,
) -> None:
    for location, values in (("query", query), ("body", body)):
        here = field is not None and field.location == location
        if values is None:
            if here:
                reject()
            continue
        for key, child in values.items():
            if (child == CREDENTIAL) != (here and field.key == key):
                reject()
        if here and field.key not in values:
            reject()


def request_leaves(request: "MmrPushConfig | MmrPullConfig | DmDeliveryConfig") -> int:
    body = None if isinstance(request, DmDeliveryConfig) else request.body
    values = [*request.query.values(), *(body or {}).values()]
    return sum(template_leaves(value) for value in values)


class MmrPushConfig(ConfigRecord):
    path: RequestPath = "/api/v1/organizations/{org_id}/mmr"
    query: QueryTemplate = Field(default_factory=dict)
    body: BodyTemplate | None = None
    credential_field: CredentialField | None = None

    @model_validator(mode="after")
    def _one_credential_slot_and_body_is_only_it(self) -> Self:
        field = self.credential_field
        _check_credential_slot(self.query, self.body, field)
        if self.body is not None and (
            field is None or field.location != "body" or set(self.body) != {field.key}
        ):
            reject()
        return self


class MmrPullConfig(ConfigRecord):
    path: RequestPath = "/"
    method: Literal["GET", "POST"] = "GET"
    query: QueryTemplate = Field(default_factory=dict)
    body: BodyTemplate | None = None
    credential_field: CredentialField | None = None
    request_mode: Literal["org", "member_batches", "per_member"] = "org"
    acknowledge_per_member: bool = False
    mapping: ResponseMapping = Field(default_factory=ResponseMapping)
    pagination: PaginationConfig = Field(default_factory=PaginationConfig)

    @model_validator(mode="after")
    def _get_has_no_body_and_one_credential_slot(self) -> Self:
        if self.method == "GET" and self.body is not None:
            reject()
        _check_credential_slot(self.query, self.body, self.credential_field)
        return self


DeliverableKind = Literal[
    "signup_reminder",
    "signup_confirmation",
    "tournament_draft_link",
    "tournament_herodraft_link",
    "lobby_info",
]
ALL_DELIVERABLE: tuple[DeliverableKind, ...] = (
    "signup_reminder",
    "signup_confirmation",
    "tournament_draft_link",
    "tournament_herodraft_link",
    "lobby_info",
)


class DmOutcomeRecord(Protocol):
    pk: int
    dm_id: int
    sequence: int
    status: str
    attempt: int
    recorded_at: datetime
    verified_organization_id: int | None
    verified_recipient_id: int | None
    snapshot: dict[str, JsonValue]


DmTerminalStatus = Literal[
    "sent",
    "unknown",
    "failed",
    "skipped_test_mode",
    "skipped_no_discord",
    "skipped_disabled",
]
UtcTimestamp = Annotated[
    AwareDatetime, AfterValidator(lambda value: value.astimezone(timezone.utc))
]


class DmWireRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class DmDeliveryDm(DmWireRecord):
    ledger_id: Annotated[int, Field(strict=True, gt=0)]
    sequence: Annotated[int, Field(strict=True, ge=0)]
    attempt: Annotated[int, Field(strict=True, ge=0)]
    kind: DeliverableKind
    status: DmTerminalStatus
    created_at: UtcTimestamp
    sent_at: UtcTimestamp | None
    finished_at: UtcTimestamp | None
    error_code: Annotated[int, Field(strict=True)] | None
    has_components: Annotated[bool, Field(strict=True)]


class DmDeliveryRecipient(DmWireRecord):
    org_user_id: Annotated[int, Field(strict=True, gt=0)]
    discord_id: Annotated[str, StringConstraints(min_length=1)]


class DmDeliverySubject(DmWireRecord):
    type: Literal["event", "tournament", "game_lobby"]
    id: Annotated[int, Field(strict=True, gt=0)]
    event_id: Annotated[int, Field(strict=True, gt=0)] | None
    tournament_id: Annotated[int, Field(strict=True, gt=0)] | None
    game_id: Annotated[int, Field(strict=True, gt=0)] | None
    lobby_id: Annotated[int, Field(strict=True, gt=0)] | None
    draft_id: Annotated[int, Field(strict=True, gt=0)] | None
    herodraft_id: Annotated[int, Field(strict=True, gt=0)] | None
    discord_event_id: Annotated[int, Field(strict=True, gt=0)] | None
    activity: Annotated[bool, Field(strict=True)] | None
    side: Literal["radiant", "dire"] | None
    signup_result: (
        Literal["signed_up", "tentative", "declined", "screenshot_saved"] | None
    )


class DmDeliveryPayload(DmWireRecord):
    type: Literal["discord_dm"] = "discord_dm"
    schema_version: Literal[1] = 1
    delivery_id: UUID
    organization_id: Annotated[int, Field(strict=True, gt=0)]
    dm: DmDeliveryDm
    recipient: DmDeliveryRecipient
    subject: DmDeliverySubject

    @model_validator(mode="after")
    def _subject_matches_kind(self) -> Self:
        subject_type, fields = DM_SUBJECT_FIELDS[self.dm.kind]
        subject = self.subject
        id_field = {"event": "event_id", "tournament": "tournament_id"}.get(
            subject_type, "lobby_id"
        )
        unused = set(DmDeliverySubject.model_fields) - {"type", "id", *fields}
        if (
            subject.type != subject_type
            or getattr(subject, id_field) != subject.id
            or any(getattr(subject, name) is not None for name in unused)
        ):
            raise ValueError("DM subject does not match kind")
        return self


DM_SUBJECT_FIELDS: dict[str, tuple[str, frozenset[str]]] = {
    "tournament_draft_link": (
        "tournament",
        frozenset({"tournament_id", "game_id", "draft_id", "activity"}),
    ),
    "tournament_herodraft_link": (
        "tournament",
        frozenset({"tournament_id", "game_id", "herodraft_id", "activity"}),
    ),
    "lobby_info": ("game_lobby", frozenset({"lobby_id", "side"})),
    "signup_reminder": ("event", frozenset({"event_id", "discord_event_id"})),
    "signup_confirmation": ("event", frozenset({"event_id", "signup_result"})),
}


def _org_only_path(path: str) -> str:
    if "{game_type}" in path:
        reject()
    return path


class DmDeliveryConfig(ConfigRecord):
    path: Annotated[RequestPath, AfterValidator(_org_only_path)] = (
        "/api/v1/organizations/{org_id}/discord-dms"
    )
    query: QueryTemplate = Field(default_factory=dict)
    credential_field: CredentialField | None = None
    kinds: list[DeliverableKind] = Field(default_factory=lambda: list(ALL_DELIVERABLE))
    include_unsent: bool = False

    @model_validator(mode="after")
    def _unique_kinds_and_query_credential_slot(self) -> Self:
        for value in self.query.values():
            if isinstance(value, str) and value in PLACEHOLDERS - {"{{org.id}}"}:
                reject()
        if len(set(self.kinds)) != len(self.kinds):
            reject()
        field = self.credential_field
        if field is not None and field.location != "query":
            reject()
        _check_credential_slot(self.query, None, field)
        return self


class ConnectionConfig(ConfigRecord):
    name: Annotated[str, Field(min_length=1, max_length=64)] = "Connection"
    enabled: bool = False
    inbound_enabled: bool = False
    mmr_push_enabled: bool = False
    mmr_pull_enabled: bool = False
    promotion_push_enabled: bool = False
    dm_delivery_enabled: bool = False
    operations: list[
        Literal[
            "mmr:read",
            "mmr:write",
            "promotion:import",
            "promotion:read",
            "promotion:write",
        ]
    ] = Field(default_factory=list)
    outbound_base_url: Annotated[str, Field(max_length=2048)] = ""
    outbound_auth: Literal["none", "bearer", "api_key_header", "api_key_field"] = "none"
    mmr_push_config: MmrPushConfig = Field(default_factory=MmrPushConfig)
    mmr_pull_config: MmrPullConfig = Field(default_factory=MmrPullConfig)
    dm_delivery_config: DmDeliveryConfig = Field(default_factory=DmDeliveryConfig)
    game_type: Annotated[int, Field(ge=0, le=32767)] | None = None
    overwrite_policy: Literal["missing_only", "unverified_only", "replace"] = (
        "missing_only"
    )
    mark_verified: bool = False
    interval_minutes: Annotated[int, Field(ge=15, le=10080)] | None = None

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            reject()
        return value

    @field_validator("game_type")
    @classmethod
    def _known_game_type(cls, value: int | None) -> int | None:
        if value is not None and value not in GameType.values:
            reject()
        return value

    @field_validator("outbound_base_url")
    @classmethod
    def _base_url_is_origin_without_query(cls, value: str) -> str:
        if not value:
            return value
        try:
            canonical_origin(value)
            query = urlsplit(value).query
        except (InvalidOriginError, ValueError):
            reject()
        if query or "{" in value or "}" in value:
            reject()
        return value

    @model_validator(mode="after")
    def _outbound_rules(self) -> Self:
        push, pull = self.mmr_push_config, self.mmr_pull_config
        dm = self.dm_delivery_config
        if not self.outbound_base_url and (
            self.outbound_auth != "none"
            or self.mmr_push_enabled
            or self.mmr_pull_enabled
            or self.promotion_push_enabled
            or self.dm_delivery_enabled
        ):
            reject()
        field_auth = self.outbound_auth == "api_key_field"
        if not field_auth and (
            push.credential_field or pull.credential_field or dm.credential_field
        ):
            reject()
        if (
            request_leaves(push) + request_leaves(pull) + request_leaves(dm)
            > TEMPLATE_LEAVES
        ):
            reject("config_too_large")
        if field_auth and (
            (
                (self.mmr_pull_enabled or pull != MmrPullConfig())
                and pull.credential_field is None
            )
            or (self.mmr_push_enabled and push.credential_field is None)
            or (self.dm_delivery_enabled and dm.credential_field is None)
        ):
            reject()
        if self.dm_delivery_enabled and not dm.kinds:
            reject()
        return self


@dataclass(frozen=True, slots=True)
class SnapshotMember:
    org_user_id: int
    steam_account_id: int | None
    discord_id: str | None
    revision: int = 0


@dataclass(frozen=True, slots=True)
class MemberSnapshot:
    organization_id: int
    game_type: int
    members: tuple[SnapshotMember, ...] = ()


@dataclass(frozen=True, slots=True)
class MappedRow:
    page: int
    index: int
    player_id: str | None
    mmr: int | None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class MappedPage:
    rows: tuple[MappedRow, ...]
    has_more: bool = False
    next_cursor: str | int | None = None


class DmDeliveryStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fence: UUID
    refill_remaining: Annotated[int, Field(strict=True, ge=0, le=49)] = 0


@dataclass(frozen=True, slots=True)
class StepResult:
    state: str
    continuation: bool
    error_code: str | None = None
    fence: UUID | None = None
    next_claim: "WorkClaim | None" = None


@dataclass(frozen=True, slots=True)
class WorkClaim:
    run_id: UUID
    fence: UUID
    kind: Literal["run", "mmr_delivery", "dm_delivery"] = "run"
