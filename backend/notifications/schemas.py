"""Wire contracts for the internal notifications API (views and client share them)."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from discordbot.schemas import DiscordId
from notifications.models.delivery import DeliveryStatus
from notifications.registry import Channel

PLAN_CHUNK = 100
RECORD_CHUNK = 500

PlanItemOutcome = Literal[
    "send", "suppressed_opt_out", "duplicate", "skipped_no_discord", "unknown_recipient"
]


class RecipientRef(BaseModel):
    user_id: int | None = None
    discord_id: DiscordId | None = None

    @model_validator(mode="after")
    def _one_set(self) -> Self:
        if self.user_id is None and self.discord_id is None:
            raise ValueError("recipient needs user_id or discord_id")
        return self


class PlanBody(BaseModel):
    message_key: str
    channel: Channel = Channel.DM
    recipients: Annotated[
        list[RecipientRef], Field(min_length=1, max_length=PLAN_CHUNK)
    ]
    organization_id: int | None = None
    event_id: int | None = None
    tournament_id: int | None = None
    dedupe_scope: (
        Annotated[str, StringConstraints(min_length=1, max_length=150)] | None
    ) = None


class PlanItem(BaseModel):
    index: int
    user_id: int | None
    outcome: PlanItemOutcome
    delivery_id: int | None = None
    discord_user_id: str = ""
    # For "duplicate": the status of the row that already holds the dedupe key,
    # and the outcome this plan would give the member now.
    existing_status: str | None = None
    decision: PlanItemOutcome | None = None


class PlanResponse(BaseModel):
    message_key: str
    items: list[PlanItem]
    essential: bool
    dm_fallback_ephemeral: bool


class ResultBody(BaseModel):
    delivery_id: int
    status: DeliveryStatus
    error_code: int | None = None
    http_status: int | None = None
    dm_id: int | None = None


class RecordBody(BaseModel):
    results: Annotated[list[ResultBody], Field(min_length=1, max_length=RECORD_CHUNK)]


class RecordResponse(BaseModel):
    updated: int
    ignored: int
