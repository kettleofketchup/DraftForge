from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
)
from pydantic_core import PydanticCustomError

from common.safe_http.permit import CHALLENGE_PATH

Capability = Literal["mmr_pull", "mmr_push", "promotion_push"]
CAPABILITIES: Final[tuple[Capability, ...]] = ("mmr_pull", "mmr_push", "promotion_push")

RevocationReason = Literal[
    "origin_changed",
    "credential_changed",
    "key_rotated",
    "key_revoked",
    "expired",
    "origin_blocked",
    "adoption_changed",
    "deployment_origin_changed",
    "withdrawn",
    "superseded",
]
CapabilityStateName = Literal["granted", "pending", "none", "expired", "revoked"]
ConsentSource = Literal["destination", "operator_attested"]
ChallengeStateName = Literal[
    "queued",
    "sending",
    "delivered",
    "undelivered",
    "unknown_connection",
    "opted_out",
    "consumed",
    "expired",
    "exhausted",
]


class _Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class CapabilityConsentState(_Wire):
    state: CapabilityStateName
    granted_at: datetime | None = None
    expires_at: datetime | None = None
    reason: RevocationReason | None = None
    source: ConsentSource | None = None


class ConsentCapabilities(_Wire):
    mmr_pull: CapabilityConsentState
    mmr_push: CapabilityConsentState
    promotion_push: CapabilityConsentState


class ConsentChallengeState(_Wire):
    state: ChallengeStateName
    capabilities: list[Capability]
    sent_at: datetime | None = None
    expires_at: datetime | None = None
    delivery_reason: str | None = None
    next_allowed_at: datetime | None = None


class ConsentState(_Wire):
    connection_ref: str
    origin: str | None
    capabilities: ConsentCapabilities
    challenge: ConsentChallengeState | None = None
    callback_path: str
    challenge_path: str = CHALLENGE_PATH


def _unique(value: list[Capability]) -> list[Capability]:
    if len(set(value)) != len(value):
        raise PydanticCustomError("duplicate_capability", "capabilities must be unique")
    return value


def _version(value: object) -> object:
    if type(value) is not int:
        raise PydanticCustomError("invalid_version", "version must be the integer 1")
    return value


Capabilities = Annotated[
    list[Capability], Field(min_length=1, max_length=3), AfterValidator(_unique)
]
Version = Annotated[Literal[1], BeforeValidator(_version)]
Nonce = Annotated[str, StringConstraints(pattern=r"^dfc_[A-Za-z0-9_-]{43}$")]
ConnectionRef = Annotated[str, StringConstraints(pattern=r"^dfconn_[0-9a-f]{16}$")]


class ConsentChallengeRequest(_Wire):
    config_version: Annotated[StrictInt, Field(ge=1)]
    capabilities: Capabilities


class ConsentChallengePayload(_Wire):
    type: Literal["draftforge.consent_challenge"]
    version: Version
    challenge: Nonce = Field(repr=False)
    connection_ref: ConnectionRef
    organization_id: Annotated[StrictInt, Field(ge=1)]
    capabilities: Capabilities
    expires_at: AwareDatetime


class ConsentHello(_Wire):
    type: Literal["draftforge.consent"]
    version: Version
    challenge: Nonce = Field(repr=False)
    connection_ref: ConnectionRef
    capabilities: Capabilities


class ConsentWithdraw(_Wire):
    type: Literal["draftforge.consent_withdraw"]
    version: Version
    capabilities: Capabilities


ConsentMessage = Annotated[ConsentHello | ConsentWithdraw, Field(discriminator="type")]


class ConsentReconcileRequest(_Wire):
    capabilities: Capabilities


class ConsentAttestation(_Wire):
    capability: Literal["promotion_push"]
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]


class ConsentRenewalRequest(_Wire):
    pass
