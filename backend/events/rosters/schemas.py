"""Roster template and roster read models. No Django imports: exported under `python -I`."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from pydantic_core import PydanticCustomError

# Mirrors of the TextChoices in events.constants (pinned by ChoiceParityTest).
PlacementValue = Literal["main", "fill", "awaiting_sort", "out_of_range", "none"]
SeatKindValue = Literal["reserved", "held", "captain", "priority"]
TemplateSeatKind = Literal["reserved", "captain", "priority"]
SeatFillModeValue = Literal["staff_grant", "auto_role"]
MaybePlacementValue = Literal["separate", "fill_list"]
MultiRosterFitValue = Literal["awaiting_sort", "first_roster"]
PreCullPromotionValue = Literal["line_order", "main_tier0_only"]
OnMissing = Literal["out_of_range", "last_tier"]

MAX_ROSTERS = 8

RosterKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")]
MetricKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,64}$")]
DiscordId = Annotated[str, StringConstraints(pattern=r"^\d{17,20}$")]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Response(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class GateSpec(_Request):
    metric: MetricKey
    unit: str = Field(default="", max_length=32)
    min: int | None = None
    max: int | None = None
    band_size: int = Field(gt=0)
    band_count: int = Field(default=0, ge=0)
    on_missing: OnMissing = "out_of_range"

    @model_validator(mode="after")
    def _bounds(self) -> Self:
        if self.min is None and self.max is None:
            raise PydanticCustomError("gate_unbounded", "Set a gate min or max.")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise PydanticCustomError("gate_inverted", "Gate min must not exceed max.")
        return self


class SpecialSeatSpec(_Request):
    kind: TemplateSeatKind
    count: int = Field(ge=1)
    label: str = Field(default="", max_length=64)
    role_id: DiscordId | None = None
    fill_mode: SeatFillModeValue = "staff_grant"
    maybe_allowed: bool = False

    @model_validator(mode="after")
    def _role(self) -> Self:
        if self.kind == "priority" and self.role_id is None:
            raise PydanticCustomError(
                "seat_role_required", "Priority seats need a role_id."
            )
        if self.fill_mode == "auto_role" and self.kind != "priority":
            raise PydanticCustomError(
                "seat_auto_role", "Only priority seats can use auto_role."
            )
        return self


class RosterSpec(_Request):
    key: RosterKey
    name: str = Field(min_length=1, max_length=64)
    capacity: int = Field(ge=1)
    gates: list[GateSpec] = []
    special_seats: list[SpecialSeatSpec] = []

    @model_validator(mode="after")
    def _seats_fit(self) -> Self:
        seats = sum(seat.count for seat in self.special_seats)
        if seats > self.capacity:
            raise PydanticCustomError(
                "seats_over_capacity",
                "Special seats ({seats}) exceed capacity ({capacity}).",
                {"seats": seats, "capacity": self.capacity},
            )
        return self


class RosterTemplate(_Request):
    rosters: list[RosterSpec] = Field(min_length=1, max_length=MAX_ROSTERS)

    @model_validator(mode="after")
    def _unique_keys(self) -> Self:
        keys = [roster.key for roster in self.rosters]
        if len(set(keys)) != len(keys):
            raise PydanticCustomError(
                "roster_keys_unique", "Roster keys must be unique."
            )
        return self


class EventRosterSeatOut(_Response):
    id: int
    kind: SeatKindValue
    label: str
    role_id: str
    fill_mode: SeatFillModeValue
    maybe_allowed: bool
    held_for_discord_id: str
    held_for_note: str
    signup: int | None
    granted_by: int | None
    granted_at: datetime | None


class EventRosterOut(_Response):
    id: int
    key: str
    name: str
    order: int
    capacity: int | None
    gates: list[GateSpec]
    tournament: int | None
    seats: list[EventRosterSeatOut]


class RosterSeatView(_Response):
    id: int
    kind: SeatKindValue
    label: str
    role_id: str
    role_name: str = ""
    role_color: int = 0
    signup: int | None
    held_for_discord_id: str
    held_for_note: str


class RosterEntry(_Response):
    signup: int
    user: int
    status: str
    commitment: str
    fill_tier: int | None
    placement_locked: bool
    forced: bool
    priority_role_id: str
    line_seq: int | None
    signed_up_at: datetime | None
    placed_at: datetime | None
    in_special_seat: bool
    seat_kind: str | None


class RosterListView(_Response):
    id: int
    key: str
    name: str
    capacity: int | None
    special_seats: int
    general_capacity: int | None
    open_seats: int | None
    main: list[RosterEntry]
    fill: list[RosterEntry]
    # Reserved, captain and priority seats; their occupants are also in main.
    seats: list[RosterSeatView]
    held: list[RosterSeatView]


class RosterView(_Response):
    rosters: list[RosterListView]
    awaiting_sort: list[RosterEntry]
    out_of_range: list[RosterEntry]


class HoldSeatIn(_Request):
    discord_id: DiscordId | None = None
    note: str = Field(min_length=1, max_length=200)


class GrantSeatIn(_Request):
    signup_id: int
    reason: str = Field(default="", max_length=2000)


class ReleaseSeatIn(_Request):
    reason: str = Field(default="", max_length=2000)
    to: Literal["fill", "none"] = "fill"


class EventRostersApi(BaseModel):
    roster_template: RosterTemplate
    event_roster: EventRosterOut
    roster_seat_view: RosterSeatView
    roster_view: RosterView
    hold_seat_in: HoldSeatIn
    grant_seat_in: GrantSeatIn
    release_seat_in: ReleaseSeatIn


def template_error_messages(exc: ValidationError) -> list[str]:
    messages = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error["loc"])
        messages.append(f"{loc}: {error['msg']}" if loc else error["msg"])
    return messages
