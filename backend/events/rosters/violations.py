"""Rule-naming seating violations for staff placement (RS-38)."""

from __future__ import annotations

from dataclasses import dataclass

from events.models import EventRoster, EventRosterSeat
from events.rosters.gates import gate_distance
from events.rosters.metrics import GATE_METRICS, gate_org_user, resolve_metric
from events.rosters.schemas import GateSpec
from events.signups.overrides import Violation

GATE_OUTSIDE: str = "gate_outside"
GATE_OUT_OF_RANGE: str = "gate_out_of_range"
OVER_CAPACITY: str = "over_capacity"
SPECIAL_SEAT_ROLE_MISMATCH: str = "special_seat_role_mismatch"
MAYBE_SPECIAL_SEAT: str = "maybe_special_seat"
MAYBE_FORCED_MAIN: str = "maybe_forced_main"

SEATING_CODES: tuple[str, ...] = (
    GATE_OUTSIDE,
    GATE_OUT_OF_RANGE,
    OVER_CAPACITY,
    SPECIAL_SEAT_ROLE_MISMATCH,
    MAYBE_SPECIAL_SEAT,
    MAYBE_FORCED_MAIN,
)


@dataclass(frozen=True)
class _GateMiss:
    gate: GateSpec
    value: int | None
    distance: int | None


def _number(value: int, unit: str) -> str:
    return f"{value:,} {unit}" if unit else f"{value:,}"


def _bounds(gate: GateSpec) -> str:
    if gate.min is not None and gate.max is not None:
        return f"{gate.min:,}\u2013{gate.max:,}"
    bound = gate.min if gate.min is not None else gate.max
    return f"{bound:,}"


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _worst_gate(
    organization_id: int | None, user_id: int, gates: list[GateSpec]
) -> _GateMiss | None:
    org_user = gate_org_user(organization_id, user_id)
    worst: _GateMiss | None = None
    for gate in gates:
        value = resolve_metric(gate.metric, org_user)
        distance = gate_distance(gate, value)
        if distance is None:
            return _GateMiss(gate, value, None)
        if distance > 0 and (worst is None or distance > (worst.distance or 0)):
            worst = _GateMiss(gate, value, distance)
    return worst


def _gate_message(miss: _GateMiss, roster: EventRoster) -> str:
    gate = miss.gate
    metric = GATE_METRICS.get(gate.metric)
    label = metric.label if metric is not None else gate.metric
    owner = f"{roster.name}'s"
    if miss.value is None:
        return f"No {label} on file for {owner} gate"
    shown = _number(miss.value, gate.unit)
    if miss.distance is None:
        return f"{label} {shown} is outside every band of {owner} {_bounds(gate)} gate"
    side = "below" if gate.min is not None and miss.value < gate.min else "above"
    return f"{label} {shown} is {side} {owner} {_bounds(gate)} gate"


def gate_violation(
    org_id: int | None, user_id: int, roster: EventRoster
) -> Violation | None:
    """The worst gate the member sits outside on ``roster``; None inside every gate."""
    gates = [GateSpec.model_validate(raw) for raw in roster.gates or []]
    if not gates:
        return None
    miss = _worst_gate(org_id, user_id, gates)
    if miss is None:
        return None
    gate = miss.gate
    metric = GATE_METRICS.get(gate.metric)
    return Violation(
        code=GATE_OUT_OF_RANGE if miss.distance is None else GATE_OUTSIDE,
        rule="roster-gate",
        message=_gate_message(miss, roster),
        category="seating",
        params={
            "roster_key": roster.key,
            "roster_name": roster.name,
            "metric": gate.metric,
            "value": miss.value,
            "min": gate.min,
            "max": gate.max,
            "distance": miss.distance,
            "unit": gate.unit or (metric.default_unit if metric else ""),
        },
    )


def over_capacity_violation(
    roster: EventRoster, *, capacity: int, seated: int
) -> Violation:
    return Violation(
        code=OVER_CAPACITY,
        rule="capacity",
        message=(
            f"{roster.name} is full ({seated} of {capacity}); "
            f"this seats a {_ordinal(seated + 1)} player"
        ),
        category="seating",
        params={"roster_key": roster.key, "capacity": capacity, "seated": seated},
    )


def role_mismatch_violation(
    seat: EventRosterSeat, role_ids: frozenset[str] | None
) -> Violation | None:
    """None when the seat needs no role or the member holds it; unknown roles mismatch."""
    if not seat.role_id or (role_ids is not None and seat.role_id in role_ids):
        return None
    verified = role_ids is not None
    message = (
        f"Member doesn't have the Discord role this {seat.get_kind_display()} seat needs"
        if verified
        else "Couldn't confirm the member has this seat's Discord role"
    )
    return Violation(
        code=SPECIAL_SEAT_ROLE_MISMATCH,
        rule="special-seat-role",
        message=message,
        category="seating",
        params={"seat_id": seat.pk, "role_id": seat.role_id, "verified": verified},
    )


def maybe_special_seat_violation(seat: EventRosterSeat) -> Violation:
    return Violation(
        code=MAYBE_SPECIAL_SEAT,
        rule="maybe-no-special-seat",
        message="'Maybe' member in a seat that doesn't allow Maybe",
        category="seating",
        params={"seat_id": seat.pk},
    )


def maybe_forced_main_violation(roster: EventRoster) -> Violation:
    return Violation(
        code=MAYBE_FORCED_MAIN,
        rule="maybe-on-fill",
        message=(
            "'Maybe' member seated in main; "
            "Maybe members normally wait on the fill list"
        ),
        category="seating",
        params={"roster_key": roster.key},
    )
