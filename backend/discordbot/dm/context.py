from collections.abc import Mapping
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from discordbot.models import DMKind
from surveys.schemas import MessagePurpose


class _Context(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SignupReminderContext(_Context):
    live_v2: bool = False
    live_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    discord_event_id: int | None = None
    repeater_id: int | None = None


class TournamentLinkContext(_Context):
    draft_id: int | None = None
    game_id: int | None = None
    activity: bool = False


class LobbyInfoContext(_Context):
    side: Literal["radiant", "dire"]


class SignupConfirmationContext(_Context):
    result: Literal["signed_up", "tentative", "declined", "screenshot_saved", "refused"]
    source: Literal["interaction", "reaction", "web"] = "interaction"
    interaction_id: int | str | None = None
    source_message_id: str | None = Field(default=None, pattern=r"^[0-9]{17,20}$")
    attempt_id: str | None = None

    @model_validator(mode="after")
    def _source_identifiers(self) -> Self:
        if self.source == "interaction":
            if self.interaction_id is None:
                raise ValueError("interaction source requires interaction_id")
            if self.source_message_id is not None or self.attempt_id is not None:
                raise ValueError("interaction source takes no reaction identifiers")
            return self
        if self.interaction_id is not None:
            raise ValueError(f"{self.source} source takes no interaction_id")
        if self.source == "web":
            if self.source_message_id is not None or self.attempt_id is None:
                raise ValueError("web source requires attempt_id and no message id")
        elif self.source_message_id is None or self.attempt_id is None:
            raise ValueError("reaction source requires message and attempt ids")
        if str(UUID(self.attempt_id)) != self.attempt_id:
            raise ValueError("attempt_id must be a canonical UUID")
        return self


class LeadershipReviewContext(_Context):
    snapshot_id: int
    part: int
    parts: int
    trait_ids: list[int]


class ProfileReminderContext(_Context):
    gaps: list[
        Literal[
            "steam_id_missing",
            "profile_incomplete",
            "dota_rank_undeclared",
            "rank_screenshot_missing",
            "battlecup_screenshot_missing",
        ]
    ] = Field(min_length=1)


class SurveyDMContext(_Context):
    survey_id: UUID
    purpose: MessagePurpose


class FriendIdCheckContext(_Context):
    result: Literal["not_found", "unconfirmed"]


class SeasonNoticeContext(_Context):
    notice_id: int
    message_key: str = Field(pattern=r"^season\.[a-z_]+$")
    match_id: int | None = None
    team_id: int | None = None


class EmptyContext(_Context):
    pass


class _BackfillContext(_Context):
    legacy_kind_unknown: bool


CONTEXT_MODELS: dict[DMKind, type[BaseModel]] = {
    DMKind.POST_EVENT_SURVEY: SurveyDMContext,
    DMKind.SIGNUP_REMINDER: SignupReminderContext,
    DMKind.TOURNAMENT_DRAFT_LINK: TournamentLinkContext,
    DMKind.TOURNAMENT_HERODRAFT_LINK: TournamentLinkContext,
    DMKind.LOBBY_INFO: LobbyInfoContext,
    DMKind.SIGNUP_CONFIRMATION: SignupConfirmationContext,
    DMKind.LEADERSHIP_REVIEW: LeadershipReviewContext,
    DMKind.TEST_NOTIFICATION: EmptyContext,
    DMKind.PROFILE_REMINDER: ProfileReminderContext,
    DMKind.FRIEND_ID_CHECK: FriendIdCheckContext,
    DMKind.SEASON_NOTICE: SeasonNoticeContext,
}


def validate_context(
    kind: DMKind, data: Mapping[str, object], *, backfill: bool = False
) -> dict[str, object]:
    payload = dict(data)
    if (
        backfill
        and DMKind(kind) == DMKind.TOURNAMENT_DRAFT_LINK
        and set(payload) == {"legacy_kind_unknown"}
    ):
        model: type[BaseModel] = _BackfillContext
    else:
        model = CONTEXT_MODELS[DMKind(kind)]
    try:
        return model.model_validate(payload).model_dump(mode="json", exclude_unset=True)
    except ValidationError as exc:
        raise ValueError(f"invalid {kind} DM context: {exc}") from exc
