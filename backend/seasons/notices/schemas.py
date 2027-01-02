from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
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
OptionLiteral = Literal["text"]

CustomText = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, max_length=CUSTOM_TEXT_MAX),
]


class NoticeSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MessageConfig(NoticeSchema):
    key: SeasonMessageKeyLiteral
    enabled: StrictBool = True
    custom_text: CustomText = ""


def _unique_keys(value: list[MessageConfig]) -> list[MessageConfig]:
    if len({message.key for message in value}) != len(value):
        raise PydanticCustomError("invalid_request", "Each message can appear once.")
    return value


class NotificationConfig(NoticeSchema):
    schema_version: Literal[1] = SCHEMA_VERSION
    enabled: StrictBool = True
    messages: Annotated[list[MessageConfig], AfterValidator(_unique_keys)] = Field(
        default_factory=list
    )


def default_notifications() -> dict[str, object]:
    return NotificationConfig().model_dump(mode="json")


def disabled_notifications() -> dict[str, object]:
    return NotificationConfig(enabled=False).model_dump(mode="json")
