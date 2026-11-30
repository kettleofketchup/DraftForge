"""Discord guild membership payloads. Django-free."""

from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field

Snowflake = Annotated[str, Field(pattern=r"^[0-9]{17,20}$")]


class DiscordMemberPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    discord_id: Snowflake
    username: Annotated[str, Field(min_length=1, max_length=32)]
    global_name: Annotated[str, Field(max_length=32)] | None = None
    avatar: Annotated[str, Field(max_length=64)] | None = None
    nick: Annotated[str, Field(max_length=32)] | None = None
    bot: bool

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
