from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import datetime
from typing import TYPE_CHECKING, Any, Self

from django.db import transaction
from django.db.models import (
    Case,
    F,
    IntegerField,
    Max,
    OrderBy,
    Q,
    QuerySet,
    Value,
    When,
    Window,
)
from django.db.models.functions import RowNumber
from django.utils import timezone

from common.cache_utils import invalidate_after_commit
from events.constants import LINE_EXCLUDED_STATUSES, RosterPlacement, SignupStatus
from events.exceptions import ImmutableFieldError
from telemetry.logging import get_logger

if TYPE_CHECKING:
    from events.models import Event, EventSignup
    from events.schemas import SignupSnapshot

log = get_logger(__name__)

# Listed but never ranked on the waitlist: awaiting sort or out of range.
HELD_PLACEMENTS: frozenset[str] = frozenset(
    {RosterPlacement.AWAITING_SORT, RosterPlacement.OUT_OF_RANGE}
)

FIRST_FIELDS: tuple[str, ...] = (
    "first_signed_up_at",
    "first_commitment",
    "first_rsvp_class",
)


def first_value(signup: EventSignup, first: str, *, at: datetime | None = None) -> Any:
    if first == "first_signed_up_at" and at is not None:
        return at
    return getattr(signup, first.removeprefix("first_"))


def start_first_fields(signup: EventSignup) -> list[str]:
    for first in FIRST_FIELDS:
        setattr(signup, first, first_value(signup, first, at=signup.signed_up_at))
    return list(FIRST_FIELDS)


def next_line_seq(event: Event) -> int:
    current = event.signups.nocache().aggregate(m=Max("line_seq"))["m"]
    return (current or 0) + 1


def stamp(event: Event, *, at: datetime | None = None) -> dict[str, Any]:
    return {"line_seq": next_line_seq(event), "signed_up_at": at or timezone.now()}


def line_order_by() -> list[OrderBy]:
    return [F("line_seq").asc(nulls_last=True), F("pk").asc()]


RESTORED_FIELDS: tuple[str, ...] = (
    "status",
    "commitment",
    "rsvp_class",
    "signed_up_at",
    "line_seq",
)


def restore_place(signup: EventSignup, snap: SignupSnapshot) -> None:
    changed = [
        name for name in RESTORED_FIELDS if getattr(signup, name) != getattr(snap, name)
    ]
    if not changed:
        return
    for name in changed:
        setattr(signup, name, getattr(snap, name))
    signup.save(update_fields=[*changed, "updated_at"])
    invalidate_after_commit(signup.event)
    signup_id, event_id, line_seq = signup.pk, signup.event_id, signup.line_seq
    transaction.on_commit(
        lambda: log.info(
            "signup_line_place_restored",
            system="events",
            subsystem="line",
            signup_id=signup_id,
            event_id=event_id,
            line_seq=line_seq,
        )
    )


@transaction.atomic
def swap_places(a: EventSignup, b: EventSignup) -> None:
    if a.event_id != b.event_id:
        raise ValueError(
            f"Cannot swap signups across events: {a.event_id} != {b.event_id}"
        )
    a.line_seq, b.line_seq = b.line_seq, a.line_seq
    a.signed_up_at, b.signed_up_at = b.signed_up_at, a.signed_up_at
    for signup in (a, b):
        signup.save(update_fields=["line_seq", "signed_up_at", "updated_at"])
    invalidate_after_commit(a.event)
    event_id = a.event_id
    signup_ids = [a.pk, b.pk]
    line_seqs = [a.line_seq, b.line_seq]
    transaction.on_commit(
        lambda: log.info(
            "signup_line_places_swapped",
            system="events",
            subsystem="line",
            event_id=event_id,
            signup_ids=signup_ids,
            line_seqs=line_seqs,
        )
    )


def restamp_to_back(signup: EventSignup, *, reason: str) -> list[str]:
    values = stamp(signup.event)
    signup.line_seq = values["line_seq"]
    signup.signed_up_at = values["signed_up_at"]
    signup_id, event_id, line_seq = signup.pk, signup.event_id, signup.line_seq
    transaction.on_commit(
        lambda: log.info(
            "signup_line_restamped",
            system="events",
            subsystem="line",
            signup_id=signup_id,
            event_id=event_id,
            line_seq=line_seq,
            reason=reason,
        )
    )
    return ["line_seq", "signed_up_at"]


def forfeits_on_withdraw(event: Event) -> bool:
    return event.line_withdraw_forfeits


def restamps_on_switch(event: Event) -> bool:
    return event.line_switch_restamps


def waitlist_ranks(event: Event) -> dict[int, int]:
    pks = (
        event.signups.nocache()
        .filter(status=SignupStatus.WAITLISTED)
        .exclude(placement__in=HELD_PLACEMENTS)
        .order_by(*line_order_by())
        .values_list("pk", flat=True)
    )
    return {pk: rank for rank, pk in enumerate(pks, start=1)}


def ranks_if_waitlisted(
    event: Event, signups: Collection[EventSignup | None]
) -> dict[int, int]:
    if any(s is not None and s.status == SignupStatus.WAITLISTED for s in signups):
        return waitlist_ranks(event)
    return {}


def waitlist_rank(signup: EventSignup) -> int | None:
    if signup.status != SignupStatus.WAITLISTED or signup.placement in HELD_PLACEMENTS:
        return None
    if signup.line_seq is None:
        ahead = Q(line_seq__isnull=False) | Q(line_seq__isnull=True, pk__lt=signup.pk)
    else:
        ahead = Q(line_seq__lt=signup.line_seq) | Q(
            line_seq=signup.line_seq, pk__lt=signup.pk
        )
    waiting = (
        signup.event.signups.nocache()
        .filter(status=SignupStatus.WAITLISTED)
        .exclude(placement__in=HELD_PLACEMENTS)
    )
    return waiting.filter(ahead).count() + 1


def same_gate_distance(a: EventSignup, b: EventSignup) -> bool:
    """Both on the same fill tier; seated rows count as tier 0."""
    return (a.fill_tier or 0) == (b.fill_tier or 0)


class EventSignupQuerySet(QuerySet):
    def in_line_order(self) -> Self:
        return self.order_by(*line_order_by())

    def annotate_line_rank(self) -> Self:
        excluded = When(status__in=LINE_EXCLUDED_STATUSES, then=Value(1))
        return self.annotate(
            line_rank=Case(
                When(status__in=LINE_EXCLUDED_STATUSES, then=Value(None)),
                default=Window(
                    RowNumber(),
                    partition_by=[
                        F("event_id"),
                        Case(excluded, default=Value(0), output_field=IntegerField()),
                    ],
                    order_by=line_order_by(),
                ),
                output_field=IntegerField(),
            )
        )

    def annotate_waitlist_rank(self) -> Self:
        ranked = Q(status=SignupStatus.WAITLISTED) & ~Q(placement__in=HELD_PLACEMENTS)
        waiting = When(ranked, then=Value(1))
        return self.annotate(
            waitlist_rank=Case(
                When(~ranked, then=Value(None)),
                default=Window(
                    RowNumber(),
                    partition_by=[
                        F("event_id"),
                        Case(waiting, default=Value(0), output_field=IntegerField()),
                    ],
                    order_by=line_order_by(),
                ),
                output_field=IntegerField(),
            )
        )

    def update(self, **kwargs: Any) -> int:
        _block_first_fields(kwargs)
        return super().update(**kwargs)

    def bulk_update(
        self,
        objs: Iterable[EventSignup],
        fields: Iterable[str],
        *args: Any,
        **kwargs: Any,
    ) -> int:
        fields = list(fields)
        _block_first_fields(fields)
        return super().bulk_update(objs, fields, *args, **kwargs)


def _block_first_fields(names: Iterable[str]) -> None:
    blocked = [f for f in FIRST_FIELDS if f in names]
    if blocked:
        log.warning(
            "signup_first_fields_mutation_blocked",
            system="events",
            subsystem="line",
            signup_id=None,
            fields=blocked,
        )
        raise ImmutableFieldError(f"EventSignup fields are immutable: {blocked}")
