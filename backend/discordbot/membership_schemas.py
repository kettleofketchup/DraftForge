"""Discord guild membership payloads. Django-free."""

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from discordbot import membership_limits as limits

Snowflake = Annotated[str, Field(pattern=r"^[0-9]{17,20}$")]


class DiscordMemberPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    discord_id: Snowflake
    username: Annotated[str, Field(min_length=1, max_length=32)]
    global_name: Annotated[str, Field(max_length=32)] | None = None
    avatar: Annotated[str, Field(max_length=64)] | None = None
    nick: Annotated[str, Field(max_length=32)] | None = None
    bot: StrictBool

    @classmethod
    def from_discord_api(cls, member: dict[str, Any]) -> Self:
        user = member.get("user") or {}
        return cls(
            discord_id=user.get("id"),
            username=user.get("username"),
            global_name=user.get("global_name"),
            avatar=user.get("avatar"),
            nick=member.get("nick"),
            bot=bool(user.get("bot", False)),
        )

    def to_discord_api_dict(self) -> dict[str, Any]:
        return {
            "user": {
                "id": self.discord_id,
                "username": self.username,
                "global_name": self.global_name,
                "avatar": self.avatar,
                "bot": self.bot,
            },
            "nick": self.nick,
        }


Token = Annotated[str, Field(min_length=1, max_length=256)]
Nonnegative = Annotated[int, Field(strict=True, ge=0)]
FailureReason = Literal[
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
RunPhase = Literal[
    "claimed",
    "staging",
    "ready",
    "applying",
    "checking",
    "completed",
    "failed",
    "stale",
    "expired",
]


class MembershipModel(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class EmptyRequest(MembershipModel):
    pass


class TargetsRequest(MembershipModel):
    cursor: Annotated[int, Field(ge=0)] = 0


class Target(MembershipModel):
    org_id: int
    guild_id: Snowflake
    generation: Nonnegative


class TargetsResponse(MembershipModel):
    targets: Annotated[list[Target], Field(max_length=100)]
    next_cursor: int | None


class SourceClaimRequest(MembershipModel):
    guild_id: Snowflake
    producer_id: Annotated[str, Field(min_length=1, max_length=64)]
    current_owner_token: Token | None = None


class SourceClaimResponse(MembershipModel):
    epoch: UUID
    owner_token: Token
    lease_expires_at: datetime


class SourceHeartbeatRequest(MembershipModel):
    guild_id: Snowflake
    epoch: UUID
    owner_token: Token
    available: StrictBool
    hints_dropped: StrictBool = False


class AcceptedResponse(MembershipModel):
    accepted: bool


class HintRequest(MembershipModel):
    guild_id: Snowflake
    epoch: UUID
    owner_token: Token
    discord_id: Snowflake
    kind: Literal["member_changed"]
    delivery_id: Annotated[str, Field(min_length=1, max_length=256)]


class HintCheck(MembershipModel):
    check_id: UUID
    org_id: int
    generation: Nonnegative


class HintResponse(MembershipModel):
    revision: Nonnegative
    checks: list[HintCheck]


class ClaimRunsRequest(MembershipModel):
    guild_id: Snowflake | None = None
    limit: Annotated[int, Field(strict=True, ge=1, le=limits.DISPATCH_BATCH)] = (
        limits.DISPATCH_BATCH
    )


class RunHandle(MembershipModel):
    run_id: UUID
    lease_token: Token
    org_id: int
    guild_id: Snowflake
    generation: Nonnegative
    source_epoch: UUID
    source_revision: Nonnegative
    expires_at: datetime
    phase: RunPhase
    phase_cursor: Nonnegative
    lease_expires_at: datetime


class ClaimRunsResponse(MembershipModel):
    runs: Annotated[list[RunHandle], Field(max_length=limits.DISPATCH_BATCH)]


class RunLeaseRequest(MembershipModel):
    lease_token: Token


class StagePageRequest(RunLeaseRequest):
    page_index: Annotated[
        int,
        Field(strict=True, ge=0, lt=limits.MAX_RAW_MEMBERS // limits.UPLOAD_PAGE_SIZE),
    ]
    members: Annotated[
        list[DiscordMemberPayload], Field(max_length=limits.UPLOAD_PAGE_SIZE)
    ]


class StagePageResponse(MembershipModel):
    status: Literal["stored", "identical", "aborted"]


class FinalizeRequest(RunLeaseRequest):
    page_count: Annotated[
        int,
        Field(strict=True, ge=0, le=limits.MAX_RAW_MEMBERS // limits.UPLOAD_PAGE_SIZE),
    ]
    raw_count: Annotated[int, Field(strict=True, ge=1, le=limits.MAX_RAW_MEMBERS)]
    human_count: Annotated[int, Field(strict=True, ge=0, le=limits.MAX_RAW_MEMBERS)]
    digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    bot_id: Snowflake


class FinalizeResponse(MembershipModel):
    status: Literal["ready", "stale", "invalid"]


class RunProgress(MembershipModel):
    phase: RunPhase
    phase_cursor: Nonnegative
    complete: bool


class RenewResponse(MembershipModel):
    lease_expires_at: datetime


class FailRunRequest(RunLeaseRequest):
    error_code: FailureReason


class ClaimChecksRequest(MembershipModel):
    scope: Literal["run", "pending"]
    run_id: UUID | None = None
    lease_token: Token | None = None
    limit: Annotated[int, Field(strict=True, ge=1, le=limits.CHECK_BATCH)] = (
        limits.CHECK_BATCH
    )

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        if self.scope == "run" and (self.run_id is None or self.lease_token is None):
            raise ValueError("Run scope requires a run id and lease token")
        if self.scope == "pending" and (
            self.run_id is not None or self.lease_token is not None
        ):
            raise ValueError("Pending scope cannot carry a run lease")
        return self


class CheckHandle(MembershipModel):
    token: Token
    discord_id: Snowflake
    guild_id: Snowflake
    claimed_at: datetime
    baseline_revision: Nonnegative
    expires_at: datetime


class ClaimChecksResponse(MembershipModel):
    checks: Annotated[list[CheckHandle], Field(max_length=limits.CHECK_BATCH)]


class AccessProofPayload(MembershipModel):
    bot_id: Snowflake
    guild_id: Snowflake
    checked_at: datetime

    @field_validator("checked_at", mode="before")
    @classmethod
    def aware_utc_datetime(cls, value: Any) -> datetime:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if (
            not isinstance(value, datetime)
            or value.tzinfo is None
            or value.utcoffset() != timedelta(0)
        ):
            raise ValueError("Access proof requires an aware UTC datetime")
        return value


class CheckResultPayload(MembershipModel):
    token: Token
    state: Literal["present", "absent", "unavailable"]
    member: DiscordMemberPayload | None = None
    reason: FailureReason | None = None

    @model_validator(mode="after")
    def validate_member(self) -> Self:
        if self.state == "present" and (self.member is None or self.member.bot):
            raise ValueError("Present requires a human member")
        if self.state != "present" and self.member is not None:
            raise ValueError("Only present may carry a member")
        return self


class CheckResultsRequest(MembershipModel):
    access_proof: AccessProofPayload | None = None
    results: Annotated[list[CheckResultPayload], Field(max_length=limits.CHECK_BATCH)]


class ApplyCounts(MembershipModel):
    applied: Nonnegative
    unchanged: Nonnegative
    protected: Nonnegative
    stale: Nonnegative
    failed: Nonnegative


class SweepResponse(MembershipModel):
    expired: Nonnegative
    degraded: Nonnegative
    pages_deleted: Nonnegative
    checks_requeued: Nonnegative
