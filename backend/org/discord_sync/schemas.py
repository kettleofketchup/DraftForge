from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

State = Literal[
    "disabled", "pending", "queued", "syncing", "healthy", "degraded", "blocked"
]
Reason = Literal[
    "bot_unavailable",
    "members_intent_required",
    "missing_access",
    "rate_limited",
    "fetch_failed",
    "invalid_roster",
    "repair_incomplete",
    "source_stale",
    "worker_stale",
]


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MembershipSyncSummary(ApiModel):
    added: int = Field(ge=0)
    reactivated: int = Field(ge=0)
    deactivated: int = Field(ge=0)
    protected: int = Field(ge=0)
    unlinked_unchanged: int = Field(ge=0)
    failed: int = Field(ge=0)


class MembershipSyncStatus(ApiModel):
    enabled: bool
    generation: int = Field(ge=0)
    guild_id: str | None
    state: State
    reason: Reason | None
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    next_reconcile_at: datetime | None
    manual_reconcile_available_at: datetime | None
    summary: MembershipSyncSummary
    run_id: UUID | None


class MembershipSyncPatch(ApiModel):
    enabled: bool = Field(strict=True)
    expected_generation: int = Field(ge=0, strict=True)


class MembershipSyncReconcile(ApiModel):
    expected_generation: int = Field(ge=0, strict=True)


class DiscordMembershipSyncApi(ApiModel):
    status: MembershipSyncStatus
    patch: MembershipSyncPatch
    reconcile: MembershipSyncReconcile
