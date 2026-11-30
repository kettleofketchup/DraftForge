from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from pydantic_core import PydanticCustomError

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

CHALLENGE_PATH: Final = "/.well-known/draftforge/consent"


class _Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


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


class ConsentChallengeRequest(_Wire):
    config_version: Annotated[StrictInt, Field(ge=1)]
    capabilities: Annotated[list[Capability], Field(min_length=1, max_length=3)]

    @field_validator("capabilities")
    @classmethod
    def _unique(cls, value: list[Capability]) -> list[Capability]:
        if len(set(value)) != len(value):
            raise PydanticCustomError(
                "duplicate_capability", "capabilities must be unique"
            )
        return value
