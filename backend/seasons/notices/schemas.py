from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
)
from pydantic_core import PydanticCustomError

from seasons.types import SeasonMessageKeyLiteral

SCHEMA_VERSION = 1
CUSTOM_TEXT_MAX = 500
OptionLiteral = Literal[
    "recipients", "delivery", "channel", "role", "lead_minutes", "text"
]
RecipientsLiteral = Literal["captains", "roster"]
DeliveryLiteral = Literal["dm", "channel", "both"]
ChannelOutcomeLiteral = Literal[
    "delivered", "failed", "uncertain", "unavailable", "test_mode"
]

CustomText = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, max_length=CUSTOM_TEXT_MAX),
]

DiscordId = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{17,20}$")]


def _longest_first(value: list[int]) -> list[int]:
    if len(set(value)) != len(value):
        raise PydanticCustomError("invalid_request", "Each lead time can appear once.")
    return sorted(value, reverse=True)


LeadMinutes = Annotated[
    list[Annotated[int, Field(strict=True, ge=15, le=10080, multiple_of=5)]],
    Field(min_length=1, max_length=3),
    AfterValidator(_longest_first),
]


class NoticeSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MessageConfig(NoticeSchema):
    key: SeasonMessageKeyLiteral
    enabled: StrictBool = True
    custom_text: CustomText = ""
    # None: the type's default, or not applicable when it lacks the option.
    recipients: RecipientsLiteral | None = None
    lead_minutes: LeadMinutes | None = None
    delivery: DeliveryLiteral | None = None
    # None: the season's channel, and no role.
    channel_id: DiscordId | None = None
    mention_role_id: DiscordId | None = None


def _unique_keys(value: list[MessageConfig]) -> list[MessageConfig]:
    if len({message.key for message in value}) != len(value):
        raise PydanticCustomError("invalid_request", "Each message can appear once.")
    return value


class NotificationConfig(NoticeSchema):
    schema_version: Literal[1] = SCHEMA_VERSION
    enabled: StrictBool = True
    channel_id: DiscordId | None = None
    messages: Annotated[list[MessageConfig], AfterValidator(_unique_keys)] = Field(
        default_factory=list
    )


def default_notifications() -> dict[str, object]:
    return NotificationConfig().model_dump(mode="json")


def disabled_notifications() -> dict[str, object]:
    return NotificationConfig(enabled=False).model_dump(mode="json")


class NoticeFacts(NoticeSchema):
    """Ids and frozen values that identify one fact; never names or free text."""

    team_id: int | None = None
    match_id: int | None = None
    proposal_id: int | None = None
    member_id: int | None = None
    actor_id: int | None = None
    as_admin: bool | None = None
    decided_at: AwareDatetime | None = None
    reported_at: AwareDatetime | None = None
    scheduled_at: AwareDatetime | None = None
    old_time: AwareDatetime | None = None
    new_time: AwareDatetime | None = None
    by_staff: bool | None = None
    round: int | None = None
    team_a_id: int | None = None
    team_b_id: int | None = None
    lead: int | Literal["late"] | None = None
    # The people a DM would reach were already told another way.
    channel_only: bool | None = None
    winner_id: int | None = None
    team_a_wins: int | None = None
    team_b_wins: int | None = None
    forfeit: bool | None = None
    champion_id: int | None = None
    # Set when the champion won only this division.
    division_id: int | None = None
    corrected: bool | None = None
    reopened: bool | None = None


class DmPart(NoticeSchema):
    user_ids: Annotated[list[int], Field(min_length=1)]
    organization_id: int | None
    season_id: int
    content: str
    components: list[dict[str, object]]
    context: dict[str, object]


class ChannelPart(NoticeSchema):
    channel_id: str
    guild_id: str
    title: str
    content: str
    embed: dict[str, object]
    components: list[dict[str, object]]
    allowed_mentions: dict[str, list[str]]


class PlanOut(NoticeSchema):
    action: Literal["send", "drop", "refused"]
    message_key: str
    attempt_token: str = ""
    reason: str = ""
    dm: DmPart | None = None
    channel: ChannelPart | None = None


class DmResult(NoticeSchema):
    user_id: int
    status: str
    # False when the delivery plan decided and the DM ledger was never asked.
    from_ledger: bool
    ledger_status: str | None = None


class DmReport(NoticeSchema):
    results: list[DmResult]
    auth_rejected: bool = False
    unrecorded: Annotated[int, Field(ge=0)] = 0


class ChannelReport(NoticeSchema):
    # "unavailable": this attempt certainly did not post.
    outcome: ChannelOutcomeLiteral


class ChannelStartBody(NoticeSchema):
    attempt_token: Annotated[str, Field(min_length=1)]


class FinishBody(NoticeSchema):
    attempt_token: Annotated[str, Field(min_length=1)]
    dm: DmReport | None = None
    channel: ChannelReport | None = None


class SweepOut(NoticeSchema):
    notice_ids: list[int]
