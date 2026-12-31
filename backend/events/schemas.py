"""Pydantic schemas for event-related internal API data transfer.

These schemas serve as the contract between Django (producer) and
celery workers (consumer). They validate at both ends:

Django side (serializer):
    EventTaskSchema.model_validate(EventSerializer(event).data)
    -> catches if serializer output drifts from schema

Celery side (consumer):
    event = EventTaskSchema(**api_response)
    -> catches if API response drifts from what celery expects

When Django model fields change, update BOTH the serializer AND this
schema. The Pydantic ValidationError will catch any mismatch immediately.

This module also owns the RESPONSE schemas for the Discord bot's signup-flow
internal API (``SignupActionResponse``, ``RankFlowStateResponse``). Those
shapes are the public contract of the ``handle_*`` functions in
``events.discord.handlers``, so they belong here rather than in the bot's
transport package. Request bodies for the same endpoints live in
``discordbot/schemas.py`` because they validate Discord-button payloads.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from events.eligibility_contract.requirements import SupportsGates, steam_id_rule
from events.eligibility_contract.schemas import ReasonPayload, SignupEventPresentation
from events.rosters.schemas import (
    EventRosterOut,
    MaybePlacementValue,
    MultiRosterFitValue,
    PlacementValue,
    PreCullPromotionValue,
    RosterTemplate,
)
from user.schemas import TournamentUserSchema

# Error ``message`` returned by ``handle_signup_modal_submit`` when the modal
# was built for a different game than the event's current one. The bot's
# modals prefix it with "❌ " like every other error message.
STALE_MODAL_MESSAGE = (
    "This event changed since you opened the form. "
    "Please sign up again from the event post."
)


class OrgProxy:
    """Proxy for event.organization attribute access in embed builders.

    Allows event.organization.name, .discord_server_id, .logo to work
    on both Django model instances and Pydantic EventTaskSchema.
    Also truthful (bool(proxy) == True) so `if event.organization:` works.
    """

    def __init__(self, pk: int, name: str, discord_server_id: str, logo: str) -> None:
        self.pk = pk
        self.name = name
        self.discord_server_id = discord_server_id
        self.logo = logo

    def __bool__(self) -> bool:
        return True


class EventTaskSchema(BaseModel):
    """Validates: get_event_for_task() (events/views/internal.py)"""

    id: int
    name: str
    description: str = ""
    state: str
    allow_user_signups: bool = True
    allow_on_behalf_signups: bool = False
    ineligible_signup_handling: Literal["pending_approval", "refuse"] = (
        "pending_approval"
    )
    refusal_fix_channel_id: str = ""
    refusal_fix_label: str = "Ask an event host"
    refusal_fix_host_fallback: bool = True
    scheduled_at: datetime
    ends_at: datetime | None = None
    signups_open_at: Optional[datetime] = None
    signup_close_mode: str = "roll_call"
    signup_deadline_hours: int | None = None
    staff_signup_lead_minutes: int | None = None
    contributor_signup_lead_minutes: int | None = None
    organization_id: int = 0  # the raw PK
    organization_name: str = ""
    organization_discord_server_id: str = ""
    organization_logo: str = ""
    event_repeater: Optional[int] = None
    event_repeater_id: Optional[int] = None
    event_repeater_name: Optional[str] = None
    tournament: Optional[int] = None
    tournament_name: str = ""
    tournament_league: Optional[int] = None

    @property
    def pk(self) -> int:
        return self.id

    @property
    def organization(self) -> OrgProxy:
        """Returns OrgProxy so event.organization.name works like Django."""
        return OrgProxy(
            pk=self.organization_id,
            name=self.organization_name,
            discord_server_id=self.organization_discord_server_id,
            logo=self.organization_logo,
        )

    # Counts
    signup_count: int = 0
    confirmed_count: int = 0
    max_players: Optional[int] = None
    min_players: Optional[int] = None

    # Tournament config
    tournament_type: str = "single_elimination"
    draft_type: str = "shuffle"
    game_type: int = 1
    people_per_team: int = 5
    number_of_teams: Optional[int] = None

    # Discord config
    discord_create_event: bool = False
    discord_sync_signups: bool = False
    discord_event_title: str = ""
    discord_event_description: str = ""
    discord_event_info: str = ""
    discord_signup_reminder: bool = False
    discord_signup_reminder_hours: int = 24
    discord_confirm_attendance: bool = False
    discord_confirm_attendance_hours: int = 2
    discord_profile_reminder: bool = False
    discord_profile_reminder_hours: int = 24
    discord_confirm_attendance_channel_id: str = ""
    discord_profile_reminder_channel_id: str = ""
    discord_new_event_channel_id: str = ""
    discord_mark_interested: bool = False
    discord_post_signups: bool = False
    discord_post_signups_channel_id: str = ""
    discord_announcement: bool = False
    discord_announcement_channel_id: str = ""
    discord_announcement_hours: int = 24
    discord_announcement_role_ids: list = []
    discord_signup_role_ids: list = []
    discord_start_mention: bool = False
    discord_start_mention_minutes: int = 15
    discord_start_mention_scope: str = "all_active"

    # Config
    timezone: str = "America/New_York"
    roll_call_enabled: bool = False
    require_steam_id: bool = False
    steam_id_required: bool = False
    require_mmr_verified: bool = False
    require_profile_complete: bool = False

    # Rosters (#519); inert until the placement engine reads them.
    roster_template: Optional[RosterTemplate] = None
    maybe_placement: MaybePlacementValue = "separate"
    multi_roster_fit: MultiRosterFitValue = "awaiting_sort"
    pre_cull_promotion: PreCullPromotionValue = "line_order"
    allow_single_game_signups: bool = False
    rosters: list[EventRosterOut] = Field(default_factory=list)

    model_config = {"extra": "ignore"}  # ignore extra fields from serializer


class DotaProfileSchema(BaseModel):
    """Validates: EventSignupSerializer.get_dota_profile() inline dict"""

    rank_status: str = "never"
    rank_medal: str = ""
    mmr: Optional[int] = None
    battle_cup_tier: Optional[int] = None
    rank_screenshot: Optional[str] = None
    battlecup_screenshot: Optional[str] = None
    positions: Optional[dict] = None

    model_config = {"extra": "ignore"}


class EventSignupSchema(BaseModel):
    """Validates EventSignupSerializer output (events.signups.serializers)."""

    id: int
    event: int
    user: int  # user PK
    username: Optional[str] = None  # display name, org-aware behind the member gate
    user_avatar: Optional[str] = None
    user_data: Optional[TournamentUserSchema] = None
    dota_profile: Optional[DotaProfileSchema] = None
    event_team: Optional[int] = None
    signup_type: str = "user"
    status: str = "rsvp"
    waitlist_position: Optional[int] = None
    holds_seat: bool | None = None
    unmet_requirements: list[str] = Field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    signed_up_at: Optional[str] = None
    commitment: Optional[str] = None
    rsvp_class: Optional[str] = None
    first_signed_up_at: Optional[str] = None
    line_rank: Optional[int] = None
    roster: Optional[int] = None
    placement: PlacementValue = "none"
    fill_tier: Optional[int] = None
    placement_locked: bool = False
    forced: bool = False
    priority_role_id: str = ""
    placed_at: Optional[str] = None

    @property
    def display_name(self) -> str:
        if self.user_data:
            return self.user_data.display_name
        return self.username or f"User {self.user}"

    model_config = {"extra": "ignore"}


class RepeaterSubscriberSchema(BaseModel):
    """Validates: get_repeater_subscribers() (events/views/internal.py)"""

    user_pk: int
    discord_id: str
    org_user_pk: Optional[int] = None

    model_config = {"extra": "ignore"}


class EventTemplateSchema(BaseModel):
    """Validates: get_due_scheduled_events() nested template dict"""

    name: str = ""
    template_type: str = ""
    title: str = ""
    description: str = ""
    color: str = "#7289DA"
    channel_id: str = ""
    include_rsvp: bool = True

    model_config = {"extra": "ignore"}


class ScheduledEventDueSchema(BaseModel):
    """Validates: get_due_scheduled_events() (events/views/internal.py)"""

    pk: int
    is_recurring: bool = False
    next_post_at: Optional[str] = None
    template: EventTemplateSchema = EventTemplateSchema()

    model_config = {"extra": "ignore"}


class PositionPriorities(BaseModel):
    """Per-role priority rating matching CustomUser.positions (PositionsModel).
    0 = "don't play this role", 1..5 = Favorite → Least Favorite (same scale
    the edit-profile PositionForm uses). Submitted by the web signup modal.
    """

    model_config = ConfigDict(extra="forbid")

    carry: int = Field(default=0, ge=0, le=5)
    mid: int = Field(default=0, ge=0, le=5)
    offlane: int = Field(default=0, ge=0, le=5)
    soft_support: int = Field(default=0, ge=0, le=5)
    hard_support: int = Field(default=0, ge=0, le=5)


class SignupInputPatch(BaseModel):
    """Profile patch sent by web/Discord callers to apply_signup_input.

    All fields optional - callers send only what changed. Validation rules:
    - rank_status must be one of the allowed literals (event-policy gating
      lives in apply_signup_input, not here).
    - positions accepts EITHER a priority dict (web modal: per-role 0..5,
      same shape as edit-profile) OR a list[int] in {1..5} (Discord adapter
      legacy: list of role numbers to mark as preferred, mapped to priority=1).
      apply_signup_input normalizes both into a PositionPriorities for storage.
    - battle_cup_tier in {1..8}.
    - URL fields are validated for shape + extension in apply_signup_input
      so message strings stay consistent with the Discord vocabulary.

    `extra="forbid"` rejects unknown keys so the API surface is strict.
    """

    model_config = ConfigDict(extra="forbid")

    # Format, uniqueness and the already-set rule are checked by
    # eligibility.validate_friend_id.
    steam_account_id: Optional[str] = None
    positions: Optional[PositionPriorities | list[int]] = None
    rank_status: Optional[Literal["active", "previous", "never"]] = None
    rank_medal: Optional[str] = Field(default=None, max_length=64)
    battle_cup_tier: Optional[int] = Field(default=None, ge=1, le=8)
    rank_screenshot: Optional[str] = Field(default=None, max_length=500)
    battlecup_screenshot: Optional[str] = Field(default=None, max_length=500)

    @field_validator("steam_account_id", mode="before")
    @classmethod
    def _strip_friend_id(cls, v: object) -> object:
        if isinstance(v, int) and not isinstance(v, bool):
            return str(v)
        return v.strip() if isinstance(v, str) else v

    @field_validator("positions")
    @classmethod
    def _validate_positions_range(
        cls, v: PositionPriorities | list[int] | None
    ) -> PositionPriorities | list[int] | None:
        # PositionPriorities already validates 0..5 per field; only the legacy
        # list[int] form needs the role-number range check here.
        if v is None or isinstance(v, PositionPriorities):
            return v
        for p in v:
            if p < 1 or p > 5:
                raise ValueError(f"position {p} out of range 1..5")
        return v


class StaffFriendIdIn(BaseModel):
    """Body of POST /api/events/signups/<pk>/friend-id/.

    Format, uniqueness and the already-set rule are checked by
    eligibility.validate_friend_id.
    """

    model_config = ConfigDict(extra="forbid")

    steam_account_id: Annotated[str, Field(min_length=1, max_length=64)]

    @field_validator("steam_account_id", mode="before")
    @classmethod
    def _strip_friend_id(cls, v: object) -> object:
        if isinstance(v, int) and not isinstance(v, bool):
            return str(v)
        return v.strip() if isinstance(v, str) else v


# ---------------------------------------------------------------------------
# Bot-API response schemas — contract of events.discord.handlers.handle_*.
# Validated client-side in discordbot/internal_client/signup_actions.py and
# returned by the views in discordbot/views/internal/signups.py.
# ---------------------------------------------------------------------------


class SignupModalConfig(BaseModel):
    """Base / default game config carried in the needs_modal response."""

    kind: Literal["default"] = "default"
    require_steam_id: bool = True


class SupportsDotaGates(SupportsGates, Protocol):
    """The Event fields the Dota gates read."""

    require_profile_complete: bool


class DotaModalConfig(SignupModalConfig):
    kind: Literal["dota"] = "dota"
    require_rank_screenshot: bool = False
    require_battlecup_screenshot: bool = False
    min_mmr: int | None = None
    allow_active_mmr: bool = True
    allow_previous_rank: bool = True
    allow_battlecup_rating: bool = True

    @classmethod
    def from_event(cls, event: SupportsDotaGates) -> DotaModalConfig:
        return cls(
            require_steam_id=steam_id_rule(event) is not None
            or event.require_profile_complete,
            require_rank_screenshot=event.discord_require_rank_screenshot,
            require_battlecup_screenshot=event.discord_require_battlecup_screenshot,
            min_mmr=event.min_mmr,
            allow_active_mmr=event.allow_active_mmr,
            allow_previous_rank=event.allow_previous_rank,
            allow_battlecup_rating=event.allow_battlecup_rating,
        )

    def allows_rank_status(self, rank_status: str) -> bool:
        """Whether the event accepts this rank type; unknown types are refused."""
        flag = _RANK_STATUS_ALLOW_FLAGS.get(rank_status)
        return flag is not None and getattr(self, flag)


_RANK_STATUS_ALLOW_FLAGS: dict[str, str] = {
    "active": "allow_active_mmr",
    "previous": "allow_previous_rank",
    "never": "allow_battlecup_rating",
}


class DeadlockModalConfig(SignupModalConfig):
    kind: Literal["deadlock"] = "deadlock"


# Discriminated union — REQUIRED so model_validate(dict) -> model_dump() keeps
# subclass fields. A plain `SignupModalConfig` annotation serializes by the
# base type and silently drops the Dota fields on the wire path.
ModalConfig = Annotated[
    DotaModalConfig | DeadlockModalConfig | SignupModalConfig,
    Field(discriminator="kind"),
]


def dota_require_screenshot(rank_status: str, cfg: "DotaModalConfig") -> bool:
    """Single home for the screenshot-required rule.

    Called by the Dota modal follow-up (``discordbot/components/dota.py``),
    ``DotaHandler`` (``events/discord/providers/dota.py``) and the signup
    eligibility check (``events/eligibility/checks/requirements.py``). Pure
    over the transported config so every process calls it.
    """
    if rank_status == "active":
        return cfg.require_rank_screenshot
    if rank_status == "never":
        return cfg.require_battlecup_screenshot
    return False


class SignupActionResponse(BaseModel):
    """All bot-facing handler return dicts share this shape.

    Different handlers populate different subsets; consumer code branches on
    ``action`` and reads only the relevant fields. Used as the union envelope
    so a single pydantic model can validate every signup-flow response.
    """

    event_id: int | None = None
    event: SignupEventPresentation | None = None
    reasons: list[ReasonPayload] | None = None

    # Common fields
    action: str | None = None  # signed_up | needs_modal | needs_screenshot |
    # needs_rank_details | needs_rank_status | error | tentative | declined |
    # already_declined | already_tentative | positions_saved |
    # position_set | refused | needs_modal_followup | confirm_signup
    status: str | None = None  # SignupStatus value when action == "signed_up"
    unmet_labels: list[str] | None = None  # set when status is pending_approval
    message: str | None = None  # human-readable for error / already_declined / etc.
    notice: str | None = None  # unconfirmed Friend ID notice on a signup
    fill_list: bool | None = None  # tentative: listed on the fill list as a Maybe

    # needs_modal / needs_modal_followup payload, and the Friend ID re-entry
    # modal on a refused signup
    game_type: int | None = None
    prefill: dict | None = None
    modal_config: "ModalConfig | None" = None  # discriminated

    # rank_medal_select / battle_cup_submit: needs_screenshot payload
    screenshot_type: str | None = None  # stays FLAT (views bracket-index it)

    # notify_button
    subscribed: bool | None = None

    # screenshot_upload
    success: bool | None = None
    signed_up: bool | None = None

    # save_positions
    positions: list[int] | None = None

    model_config = {"extra": "forbid"}


class RankFlowStateResponse(BaseModel):
    """Response of /api/internal/discord/rank-flow-state/.

    Built by ``DotaHandler.get_rank_flow_state`` so a client can construct the
    next ``RankDetailsView`` (``discordbot/components/dota.py``).
    ``error``/``message`` are populated only on lookup failure; otherwise the
    rank_status + require_screenshot + min_mmr fields drive the UI.
    """

    rank_status: str | None = None  # "active" | "previous" | "never"
    require_screenshot: bool = False
    min_mmr: int | None = None
    error: str | None = (
        None  # set when the lookup fails (e.g. event_not_found / no_org_user)
    )
    message: str | None = None
    model_config = {"extra": "ignore"}


class SignupSnapshot(BaseModel):
    status: str
    commitment: str
    rsvp_class: str
    signed_up_at: datetime | None = None
    line_seq: int | None = None
    waitlist_position: int | None = None
    event_team_id: int | None = None
    extra: dict[str, Any] = {}
    model_config = ConfigDict(extra="ignore")


def signed_up_text(status: str, unmet_labels: list[str] | None) -> str:
    """Discord reply after a signup; lists why it is held for approval."""
    if status == "pending_approval":
        text = "Your RSVP is pending staff approval"
    else:
        text = f"You're signed up! Status: **{status}**"
    if unmet_labels:
        text += "\nPending approval: " + ", ".join(unmet_labels)
    return text
