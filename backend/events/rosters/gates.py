"""Gate distance: how many bands a value sits outside a gate."""

import math
from collections.abc import Iterable, Mapping
from typing import Any

from events.rosters.schemas import GateSpec


def gate_distance(gate: GateSpec, value: int | None) -> int | None:
    """0 inside the bounds, else ceil(outside / band_size); None beyond band_count.

    A missing value is out of range, or on the last tier with on_missing=last_tier.
    """
    if value is None:
        return gate.band_count if gate.on_missing == "last_tier" else None
    if gate.min is not None and value < gate.min:
        outside = gate.min - value
    elif gate.max is not None and value > gate.max:
        outside = value - gate.max
    else:
        return 0
    distance = math.ceil(outside / gate.band_size)
    return distance if distance <= gate.band_count else None


def roster_distance(
    gates: Iterable[Mapping[str, Any]], values: Mapping[str, int | None]
) -> int | None:
    """Max distance over every gate (rule every-gate); None when any gate is out of range."""
    worst = 0
    for raw in gates:
        gate = GateSpec.model_validate(raw)
        distance = gate_distance(gate, values.get(gate.metric))
        if distance is None:
            return None
        worst = max(worst, distance)
    return worst
