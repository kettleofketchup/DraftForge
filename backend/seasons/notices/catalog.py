from dataclasses import dataclass
from datetime import timedelta

from seasons.notices.schemas import MessageConfig, OptionLiteral
from seasons.types import SeasonMessageKeyLiteral

COMMON_PLACEHOLDERS: tuple[str, ...] = ("season", "league")
TEAM_PLACEHOLDERS: tuple[str, ...] = (*COMMON_PLACEHOLDERS, "team")
MATCH_PLACEHOLDERS: tuple[str, ...] = (
    *COMMON_PLACEHOLDERS,
    "match",
    "match_time",
    "round",
)
RESCHEDULE_PLACEHOLDERS: tuple[str, ...] = (
    *MATCH_PLACEHOLDERS,
    "old_time",
    "new_time",
)


POST_OPTIONS: tuple[OptionLiteral, ...] = ("channel", "role", "text")
POST_EXPIRES_AFTER = timedelta(hours=6)


@dataclass(frozen=True, slots=True)
class MessageSpec:
    key: SeasonMessageKeyLiteral
    options: tuple[OptionLiteral, ...]
    placeholders: tuple[str, ...]
    default: MessageConfig
    expires_after: timedelta = timedelta(hours=24)


def _post(key: SeasonMessageKeyLiteral, *placeholders: str) -> MessageSpec:
    """A message that is only ever posted to a channel."""
    return MessageSpec(
        key=key,
        options=POST_OPTIONS,
        placeholders=(*COMMON_PLACEHOLDERS, *placeholders),
        default=MessageConfig(key=key),
        expires_after=POST_EXPIRES_AFTER,
    )


CATALOG: tuple[MessageSpec, ...] = (
    MessageSpec(
        key="season.team_approved",
        options=("text",),
        placeholders=TEAM_PLACEHOLDERS,
        default=MessageConfig(key="season.team_approved"),
    ),
    MessageSpec(
        key="season.team_rejected",
        options=("text",),
        placeholders=TEAM_PLACEHOLDERS,
        default=MessageConfig(key="season.team_rejected"),
    ),
    MessageSpec(
        key="season.result_review",
        options=("text",),
        placeholders=MATCH_PLACEHOLDERS,
        default=MessageConfig(key="season.result_review"),
    ),
    MessageSpec(
        key="season.reschedule_proposed",
        options=("text",),
        placeholders=RESCHEDULE_PLACEHOLDERS,
        default=MessageConfig(key="season.reschedule_proposed"),
    ),
    MessageSpec(
        key="season.reschedule_declined",
        options=("text",),
        placeholders=RESCHEDULE_PLACEHOLDERS,
        default=MessageConfig(key="season.reschedule_declined"),
    ),
    MessageSpec(
        key="season.match_time_changed",
        options=("recipients", "text"),
        placeholders=RESCHEDULE_PLACEHOLDERS,
        default=MessageConfig(key="season.match_time_changed", recipients="roster"),
    ),
    MessageSpec(
        key="season.roster_added",
        options=("text",),
        placeholders=TEAM_PLACEHOLDERS,
        default=MessageConfig(key="season.roster_added"),
    ),
    MessageSpec(
        key="season.roster_removed",
        options=("text",),
        placeholders=TEAM_PLACEHOLDERS,
        default=MessageConfig(key="season.roster_removed"),
    ),
    MessageSpec(
        key="season.match_reminder",
        options=("recipients", "delivery", "channel", "role", "lead_minutes", "text"),
        placeholders=MATCH_PLACEHOLDERS,
        default=MessageConfig(
            key="season.match_reminder",
            recipients="roster",
            lead_minutes=[1440],
            delivery="dm",
        ),
    ),
    _post("season.registration_open", "registration_closes"),
    _post("season.round_posted", "round"),
    _post("season.results_posted", "match", "match_time", "round", "result"),
    _post("season.bracket_posted"),
    _post("season.champion_posted", "champion"),
)

_SPECS: dict[str, MessageSpec] = {spec.key: spec for spec in CATALOG}


def spec_for(key: str) -> MessageSpec:
    """Raises KeyError for an unknown key."""
    return _SPECS[key]
