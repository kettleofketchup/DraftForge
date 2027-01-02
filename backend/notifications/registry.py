"""Catalogue of every member message DraftForge sends.

Pydantic, no Django imports: the TS/Zod exporter and the CI freshness check
load it with `python -I`. Field constraints and validators here are the single
source for the generated Zod schemas. To add a message type, add a
`MessageKey` member and a `MessageType` entry, then run
`just py::gen-message-types`.
"""

import re
from collections.abc import Iterable
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel


class Channel(StrEnum):
    DM = "dm"
    EPHEMERAL = "ephemeral"
    CHANNEL_POST = "channel_post"


class Audience(StrEnum):
    SIGNUP = "signup"
    SUBSCRIBER = "subscriber"
    TOURNAMENT_PARTICIPANT = "tournament_participant"
    MATCH_PLAYER = "match_player"
    SEASON_MEMBER = "season_member"


class GroupKey(StrEnum):
    SIGNUP_RECEIPTS = "signup_receipts"
    ATTENDANCE = "attendance"
    ROSTER_CHANGES = "roster_changes"
    PRE_GAME_REMINDERS = "pre_game_reminders"
    SERIES_UPDATES = "series_updates"
    MATCH_LINKS = "match_links"
    SEASON_ACTIONS = "season_actions"
    SEASON_UPDATES = "season_updates"
    SEASON_POSTS = "season_posts"
    CONDUCT = "conduct"


class MessageKey(StrEnum):
    RSVP_SIGNUP_RECEIPT = "rsvp.signup_receipt"
    RSVP_REACHABILITY_CHECK = "rsvp.reachability_check"
    RSVP_CONFIRM_REQUEST = "rsvp.confirm_request"
    RSVP_ESCALATION_NUDGE = "rsvp.escalation_nudge"
    EVENT_ATTENDANCE_REMINDER = "event.attendance_reminder"
    EVENT_START_MENTION = "event.start_mention"
    RSVP_PROMOTION = "rsvp.promotion"
    RSVP_ROSTER_CHANGE = "rsvp.roster_change"
    RSVP_DROP_NOTICE = "rsvp.drop_notice"
    RSVP_EVENT_CANCELLED = "rsvp.event_cancelled"
    RSVP_PRE_GAME_REMINDER = "rsvp.pre_game_reminder"
    EVENT_PROFILE_REMINDER = "event.profile_reminder"
    SERIES_SIGNUP_REMINDER = "series.signup_reminder"
    TOURNAMENT_DRAFT_LINK = "tournament.draft_link"
    TOURNAMENT_HERODRAFT_LINK = "tournament.herodraft_link"
    LOBBY_INFO = "lobby.info"
    SEASON_TEAM_APPROVED = "season.team_approved"
    SEASON_TEAM_REJECTED = "season.team_rejected"
    SEASON_RESULT_REVIEW = "season.result_review"
    SEASON_RESCHEDULE_PROPOSED = "season.reschedule_proposed"
    SEASON_RESCHEDULE_DECLINED = "season.reschedule_declined"
    SEASON_MATCH_TIME_CHANGED = "season.match_time_changed"
    SEASON_ROSTER_ADDED = "season.roster_added"
    SEASON_ROSTER_REMOVED = "season.roster_removed"
    SEASON_MATCH_REMINDER = "season.match_reminder"
    SEASON_REGISTRATION_OPEN = "season.registration_open"
    SEASON_ROUND_POSTED = "season.round_posted"
    SEASON_RESULTS_POSTED = "season.results_posted"
    SEASON_BRACKET_POSTED = "season.bracket_posted"
    SEASON_CHAMPION_POSTED = "season.champion_posted"


CONDUCT_GROUP = GroupKey.CONDUCT

MESSAGE_KEY_RE = re.compile(r"^[a-z][a-z_]*\.[a-z][a-z_]*$")
GROUP_KEY_RE = re.compile(r"^[a-z][a-z_]*$")

NonBlank = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


class RegistryModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        json_schema_serialization_defaults_required=True,
    )


class MessageGroup(RegistryModel):
    key: GroupKey
    label: NonBlank
    description: NonBlank
    opt_outable_default: bool
    essential_locked: bool = False

    @model_validator(mode="after")
    def _locked_is_not_opt_outable(self) -> Self:
        if self.essential_locked and self.opt_outable_default:
            raise ValueError(f"group {self.key!r}: locked group cannot be opt-outable")
        return self


class MessageType(RegistryModel):
    key: MessageKey
    group: GroupKey
    label: NonBlank
    description: NonBlank
    audience: Audience
    channels: Annotated[tuple[Channel, ...], Field(min_length=1)]
    essential_default: bool = False
    essential_locked: bool = False
    urgent: bool = False

    @model_validator(mode="after")
    def _check_flags(self) -> Self:
        if len(set(self.channels)) != len(self.channels):
            raise ValueError(f"message {self.key!r}: duplicate channels")
        if self.essential_locked and not self.essential_default:
            raise ValueError(
                f"message {self.key!r}: essential_locked requires essential_default"
            )
        return self


class MessageRegistry(RegistryModel):
    groups: tuple[MessageGroup, ...]
    message_types: tuple[MessageType, ...]

    @model_validator(mode="after")
    def _check_catalogue(self) -> Self:
        errors = registry_errors(self.groups, self.message_types)
        if errors:
            raise ValueError("; ".join(errors))
        return self


DM_OR_EPHEMERAL: tuple[Channel, ...] = (Channel.DM, Channel.EPHEMERAL)
DM_ONLY: tuple[Channel, ...] = (Channel.DM,)
CHANNEL_POST_ONLY: tuple[Channel, ...] = (Channel.CHANNEL_POST,)

GROUPS: tuple[MessageGroup, ...] = (
    MessageGroup(
        key=GroupKey.SIGNUP_RECEIPTS,
        label="Sign-up receipts",
        description="Confirmation that your sign-up for an event was received.",
        opt_outable_default=False,
    ),
    MessageGroup(
        key=GroupKey.ATTENDANCE,
        label="Attendance checks",
        description="Requests to confirm you will attend an event you signed up for.",
        opt_outable_default=False,
    ),
    MessageGroup(
        key=GroupKey.ROSTER_CHANGES,
        label="Roster changes",
        description="Changes to your place on an event roster or waitlist.",
        opt_outable_default=True,
    ),
    MessageGroup(
        key=GroupKey.PRE_GAME_REMINDERS,
        label="Pre-game reminders",
        description="Reminders shortly before an event you signed up for starts.",
        opt_outable_default=True,
    ),
    MessageGroup(
        key=GroupKey.SERIES_UPDATES,
        label="Series updates",
        description="News about recurring event series you subscribe to.",
        opt_outable_default=True,
    ),
    MessageGroup(
        key=GroupKey.MATCH_LINKS,
        label="Match links",
        description="Draft, hero draft and lobby details for matches you play in.",
        opt_outable_default=False,
    ),
    MessageGroup(
        key=GroupKey.SEASON_ACTIONS,
        label="Captains need to act",
        description="Season messages a captain has to act on or know about.",
        opt_outable_default=False,
    ),
    MessageGroup(
        key=GroupKey.SEASON_UPDATES,
        label="Updates",
        description="News about the season teams and matches you play in.",
        opt_outable_default=True,
    ),
    MessageGroup(
        key=GroupKey.SEASON_POSTS,
        label="Channel posts",
        description="Season news posted in a Discord channel.",
        opt_outable_default=False,
    ),
    MessageGroup(
        key=GroupKey.CONDUCT,
        label="Conduct",
        description="Messages from organizers about conduct. Always delivered.",
        opt_outable_default=False,
        essential_locked=True,
    ),
)

MESSAGE_TYPES: tuple[MessageType, ...] = (
    MessageType(
        key=MessageKey.RSVP_SIGNUP_RECEIPT,
        group=GroupKey.SIGNUP_RECEIPTS,
        label="Sign-up receipt",
        description="Sent when you sign up for an event.",
        audience=Audience.SIGNUP,
        channels=DM_OR_EPHEMERAL,
    ),
    MessageType(
        key=MessageKey.RSVP_REACHABILITY_CHECK,
        group=GroupKey.SIGNUP_RECEIPTS,
        label="Reachability check",
        description=(
            "Sent on your first sign-up for an event with a ready check, "
            "to confirm DraftForge can reach you."
        ),
        audience=Audience.SIGNUP,
        channels=DM_OR_EPHEMERAL,
        essential_default=True,
    ),
    MessageType(
        key=MessageKey.RSVP_CONFIRM_REQUEST,
        group=GroupKey.ATTENDANCE,
        label="Confirm attendance",
        description="Asks you to confirm you will attend, with the no-show policy.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
        essential_default=True,
    ),
    MessageType(
        key=MessageKey.RSVP_ESCALATION_NUDGE,
        group=GroupKey.ATTENDANCE,
        label="Confirmation deadline",
        description="A final nudge when your attendance confirmation is overdue.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
        essential_default=True,
        urgent=True,
    ),
    MessageType(
        key=MessageKey.EVENT_ATTENDANCE_REMINDER,
        group=GroupKey.ATTENDANCE,
        label="Attendance reminder",
        description="Reminds you to confirm your attendance for an event.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.EVENT_START_MENTION,
        group=GroupKey.ATTENDANCE,
        label="Start mention",
        description=(
            "Mentions you in a reply to the sign-up post shortly before "
            "an event you signed up for starts."
        ),
        audience=Audience.SIGNUP,
        channels=CHANNEL_POST_ONLY,
    ),
    MessageType(
        key=MessageKey.RSVP_PROMOTION,
        group=GroupKey.ROSTER_CHANGES,
        label="Promoted from waitlist",
        description=(
            "You moved off the waitlist into the roster. "
            "Withdraw at once if you cannot attend."
        ),
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
        essential_default=True,
        urgent=True,
    ),
    MessageType(
        key=MessageKey.RSVP_ROSTER_CHANGE,
        group=GroupKey.ROSTER_CHANGES,
        label="Roster change",
        description="Staff rejected, removed, moved or reinstated your sign-up.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.RSVP_DROP_NOTICE,
        group=GroupKey.ROSTER_CHANGES,
        label="Dropped from roster",
        description="You were dropped from the roster, for example after a missed check.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.RSVP_EVENT_CANCELLED,
        group=GroupKey.ROSTER_CHANGES,
        label="Event cancelled",
        description="An event you signed up for was cancelled.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.RSVP_PRE_GAME_REMINDER,
        group=GroupKey.PRE_GAME_REMINDERS,
        label="Pre-game reminder",
        description="Sent shortly before an event you are rostered for starts.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.EVENT_PROFILE_REMINDER,
        group=GroupKey.PRE_GAME_REMINDERS,
        label="Profile reminder",
        description="Asks you to complete your profile before an event.",
        audience=Audience.SIGNUP,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SERIES_SIGNUP_REMINDER,
        group=GroupKey.SERIES_UPDATES,
        label="Series sign-up reminder",
        description="A new event in a series you subscribe to is open for sign-up.",
        audience=Audience.SUBSCRIBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.TOURNAMENT_DRAFT_LINK,
        group=GroupKey.MATCH_LINKS,
        label="Team draft link",
        description="The link to the team draft of a tournament you are in.",
        audience=Audience.TOURNAMENT_PARTICIPANT,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.TOURNAMENT_HERODRAFT_LINK,
        group=GroupKey.MATCH_LINKS,
        label="Hero draft link",
        description="The link to the hero draft of a match you play in.",
        audience=Audience.MATCH_PLAYER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.LOBBY_INFO,
        group=GroupKey.MATCH_LINKS,
        label="Lobby details",
        description="The lobby name, password and your side for a match.",
        audience=Audience.MATCH_PLAYER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_TEAM_APPROVED,
        group=GroupKey.SEASON_ACTIONS,
        label="Team approved",
        description="Your team was approved for a season.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_TEAM_REJECTED,
        group=GroupKey.SEASON_ACTIONS,
        label="Team rejected",
        description="Your team was not accepted into a season.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_RESULT_REVIEW,
        group=GroupKey.SEASON_ACTIONS,
        label="Result reported",
        description="The other captain reported a result for you to agree with or dispute.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_RESCHEDULE_PROPOSED,
        group=GroupKey.SEASON_ACTIONS,
        label="New time proposed",
        description="The other captain proposed a new time for your match.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_RESCHEDULE_DECLINED,
        group=GroupKey.SEASON_UPDATES,
        label="New time declined",
        description="The other captain declined the new time you proposed.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_MATCH_TIME_CHANGED,
        group=GroupKey.SEASON_UPDATES,
        label="Match time changed",
        description="Your season match moved to a new time.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_ROSTER_ADDED,
        group=GroupKey.SEASON_UPDATES,
        label="Added to a roster",
        description="You were added to a season team.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_ROSTER_REMOVED,
        group=GroupKey.SEASON_UPDATES,
        label="Removed from a roster",
        description="You were removed from a season team.",
        audience=Audience.SEASON_MEMBER,
        channels=DM_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_MATCH_REMINDER,
        group=GroupKey.SEASON_UPDATES,
        label="Match reminder",
        description="Your season match is coming up.",
        audience=Audience.SEASON_MEMBER,
        channels=(Channel.DM, Channel.CHANNEL_POST),
    ),
    MessageType(
        key=MessageKey.SEASON_REGISTRATION_OPEN,
        group=GroupKey.SEASON_POSTS,
        label="Registration open",
        description="A season opened for team registration.",
        audience=Audience.SEASON_MEMBER,
        channels=CHANNEL_POST_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_ROUND_POSTED,
        group=GroupKey.SEASON_POSTS,
        label="New matches",
        description="A round or schedule was published.",
        audience=Audience.SEASON_MEMBER,
        channels=CHANNEL_POST_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_RESULTS_POSTED,
        group=GroupKey.SEASON_POSTS,
        label="Results",
        description="A match result was confirmed or corrected.",
        audience=Audience.SEASON_MEMBER,
        channels=CHANNEL_POST_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_BRACKET_POSTED,
        group=GroupKey.SEASON_POSTS,
        label="Playoff bracket",
        description="The playoff bracket was published.",
        audience=Audience.SEASON_MEMBER,
        channels=CHANNEL_POST_ONLY,
    ),
    MessageType(
        key=MessageKey.SEASON_CHAMPION_POSTED,
        group=GroupKey.SEASON_POSTS,
        label="Champion",
        description="The season has a champion.",
        audience=Audience.SEASON_MEMBER,
        channels=CHANNEL_POST_ONLY,
    ),
)


def registry_errors(
    groups: Iterable[MessageGroup], types: Iterable[MessageType]
) -> list[str]:
    """Rules that span the catalogue; per-entry rules live on the models."""
    errors: list[str] = []
    groups_by_key: dict[str, MessageGroup] = {}
    for group in groups:
        if group.key in groups_by_key:
            errors.append(f"duplicate group key {group.key!r}")
        if not GROUP_KEY_RE.match(group.key):
            errors.append(f"group {group.key!r}: bad key format")
        groups_by_key[group.key] = group
    if CONDUCT_GROUP not in groups_by_key:
        errors.append(f"missing reserved group {CONDUCT_GROUP.value!r}")
    elif not groups_by_key[CONDUCT_GROUP].essential_locked:
        errors.append(f"group {CONDUCT_GROUP.value!r} must be essential_locked")

    seen: set[str] = set()
    for m in types:
        where = f"message {m.key!r}"
        if m.key in seen:
            errors.append(f"duplicate message key {m.key!r}")
        seen.add(m.key)
        if not MESSAGE_KEY_RE.match(m.key):
            errors.append(f"{where}: bad key format (want 'area.name')")
        group = groups_by_key.get(m.group)
        if group is None:
            errors.append(f"{where}: unknown group {m.group!r}")
            continue
        if group.essential_locked and not m.essential_locked:
            errors.append(f"{where}: every {group.key} type must be essential_locked")
        if set(m.channels) == {Channel.CHANNEL_POST} and group.opt_outable_default:
            errors.append(
                f"{where}: channel_post-only types cannot be in an opt-outable group"
            )
    return errors


REGISTRY = MessageRegistry(groups=GROUPS, message_types=MESSAGE_TYPES)

_GROUPS_BY_KEY: dict[str, MessageGroup] = {g.key.value: g for g in GROUPS}
_TYPES_BY_KEY: dict[str, MessageType] = {m.key.value: m for m in MESSAGE_TYPES}


def get_message_type(key: str) -> MessageType:
    """Raises KeyError for an unknown key."""
    return _TYPES_BY_KEY[str(key)]


def get_group(key: str) -> MessageGroup:
    """Raises KeyError for an unknown key."""
    return _GROUPS_BY_KEY[str(key)]


def types_in_group(group: str) -> tuple[MessageType, ...]:
    return tuple(m for m in MESSAGE_TYPES if m.group == group)
