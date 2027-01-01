"""The placement engine: which roster and list a signup is on, and who fills a seat.

Status stays authoritative for holding a seat: a signup holds one on roster R when
its status is seat-holding and its roster is R (or null, on the event's first
roster). The engine writes placement alongside status. Every write runs under the
caller's event lock.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from django.db import models, transaction
from django.db.models import Count, Q
from django.utils import timezone

from app.cache_utils import invalidate_after_commit
from events.constants import (
    SEAT_HOLDING_STATUSES,
    Commitment,
    EventState,
    MultiRosterFit,
    PreCullPromotion,
    RosterPlacement,
    SignupAction,
    SignupStatus,
)
from events.eligibility import evaluate_signup, stamp_eligibility
from events.eligibility_contract.reasons import EligibilityResult
from events.models import (
    Event,
    EventRoster,
    EventRosterSeat,
    EventSignup,
    SignupLedgerEntry,
)
from events.ready_check_core import enrol_signup_if_live, ready_check_promotion_status
from events.roster import _roster_add_if_joins
from events.rosters.gates import roster_distance
from events.rosters.materialize import ensure_rosters
from events.rosters.metrics import gate_org_user, resolve_metric
from events.signals_rosters import seat_assigned, seat_released, signup_promoted
from events.signup_windows import LATE_STATES
from events.signups.capacity import lock_event
from events.signups.ledger import SignupActor, record_signup_change, snapshot
from events.signups.line import HELD_PLACEMENTS
from events.signups.requirements import _decide_signup_status
from org.models import OrgUser
from org.standing import api as standing
from org.standing.cache import StandingCache
from telemetry.logging import get_logger

log = get_logger(__name__)

Phase = Literal["pre_cull", "post_cull"]

PLACEMENT_FIELDS: tuple[str, ...] = (
    "roster",
    "placement",
    "fill_tier",
    "placed_at",
    "placement_locked",
    "forced",
)


@dataclass(frozen=True)
class Classification:
    """Gate distance per roster pk; None is out of range."""

    distances: dict[int, int | None]


@dataclass(frozen=True)
class PlacementDecision:
    placement: RosterPlacement
    roster: EventRoster | None
    fill_tier: int | None


def event_rosters(event: Event) -> list[EventRoster]:
    return sorted(ensure_rosters(event), key=lambda r: (r.order, r.pk))


def _gated(rosters: Collection[EventRoster]) -> bool:
    return any(roster.gates for roster in rosters)


def classify(
    event: Event,
    org_user: OrgUser | None,
    *,
    rosters: list[EventRoster] | None = None,
) -> Classification:
    rosters = event_rosters(event) if rosters is None else rosters
    metrics = {gate["metric"] for roster in rosters for gate in roster.gates}
    values = {key: resolve_metric(key, org_user) for key in metrics}
    return Classification(
        {roster.pk: roster_distance(roster.gates, values) for roster in rosters}
    )


def _classify_user(
    event: Event, user_id: int, rosters: list[EventRoster]
) -> Classification:
    if not _gated(rosters):
        return Classification({roster.pk: 0 for roster in rosters})
    org_user = gate_org_user(event.organization_id, user_id)
    return classify(event, org_user, rosters=rosters)


def roster_capacity(event: Event, roster: EventRoster, first: bool) -> int | None:
    """None is unlimited. The default roster follows max_players as it is now."""
    if event.roster_template is None and first:
        return event.max_players or None
    return roster.capacity


def _seated_q(roster: EventRoster, first: bool) -> Q:
    on_roster = Q(roster=roster) | Q(roster__isnull=True) if first else Q(roster=roster)
    return Q(status__in=SEAT_HOLDING_STATUSES) & on_roster


def special_seat_count(roster: EventRoster) -> int:
    return EventRosterSeat.objects.nocache().filter(roster=roster).count()


def open_general_seats(
    event: Event, roster: EventRoster, *, first: bool, specials: int | None = None
) -> int | None:
    """Capacity minus every special seat minus seated members outside special seats."""
    capacity = roster_capacity(event, roster, first)
    if capacity is None:
        return None
    if specials is None:
        specials = special_seat_count(roster)
    seated = (
        EventSignup.objects.nocache()
        .filter(Q(event=event) & _seated_q(roster, first))
        .aggregate(
            total=Count("pk"),
            special=Count("pk", filter=Q(roster_seat__roster=roster)),
        )
    )
    return max(0, capacity - specials - (seated["total"] - seated["special"]))


def roster_of(signup: EventSignup, rosters: list[EventRoster]) -> EventRoster:
    for roster in rosters:
        if roster.pk == signup.roster_id:
            return roster
    return rosters[0]


def has_open_seat_for(event: Event, signup: EventSignup) -> bool:
    rosters = event_rosters(event)
    roster = roster_of(signup, rosters)
    free = open_general_seats(event, roster, first=roster is rosters[0])
    return free is None or free > 0


def has_returning_seat_for(event: Event, signup: EventSignup) -> bool:
    """Whether a row coming back seated would fit on the roster its gates pick."""
    if signup.roster_id is not None:
        return has_open_seat_for(event, signup)
    roster = decide_placement(event, signup.user_id, can_seat=False).roster
    if roster is None:
        return True
    first = roster.pk == event_rosters(event)[0].pk
    free = open_general_seats(event, roster, first=first)
    return free is None or free > 0


def decide_placement(
    event: Event, user_id: int, *, can_seat: bool = True
) -> PlacementDecision:
    """Where a Main signup goes. ``can_seat=False`` (late) never takes a seat."""
    rosters = event_rosters(event)
    distances = _classify_user(event, user_id, rosters).distances
    zero = [r for r in rosters if distances[r.pk] == 0]
    if len(zero) > 1 and event.multi_roster_fit != MultiRosterFit.FIRST_ROSTER:
        return PlacementDecision(RosterPlacement.AWAITING_SORT, None, None)
    if zero:
        roster, tier = zero[0], 0
    else:
        finite = [(distances[r.pk], r) for r in rosters if distances[r.pk] is not None]
        if not finite:
            return PlacementDecision(RosterPlacement.OUT_OF_RANGE, None, None)
        nearest = min(d for d, _ in finite)
        tied = [r for d, r in finite if d == nearest]
        if len(tied) > 1:
            return PlacementDecision(RosterPlacement.AWAITING_SORT, None, None)
        roster, tier = tied[0], int(nearest or 0)
    if tier == 0 and can_seat:
        free = open_general_seats(event, roster, first=roster is rosters[0])
        if free is None or free > 0:
            return PlacementDecision(RosterPlacement.MAIN, roster, None)
    return PlacementDecision(RosterPlacement.FILL, roster, tier)


def next_waitlist_position(event: Event) -> int:
    max_pos = (
        EventSignup.objects.nocache()
        .filter(event=event, status=SignupStatus.WAITLISTED)
        .aggregate(max_pos=models.Max("waitlist_position"))["max_pos"]
    )
    return (max_pos or 0) + 1


def apply_decision(
    signup: EventSignup,
    decision: PlacementDecision,
    *,
    seated_status: str,
    event: Event,
) -> list[str]:
    """Write a decision onto the row (unsaved); returns the fields to save."""
    seated = decision.placement == RosterPlacement.MAIN
    signup.status = seated_status if seated else SignupStatus.WAITLISTED
    signup.waitlist_position = (
        next_waitlist_position(event)
        if decision.placement == RosterPlacement.FILL
        else None
    )
    signup.roster = decision.roster
    signup.placement = decision.placement
    signup.fill_tier = decision.fill_tier
    signup.placed_at = timezone.now()
    signup.placement_locked = False
    signup.forced = False
    return ["status", "waitlist_position", *PLACEMENT_FIELDS]


def place_new_signup(
    signup: EventSignup, *, event: Event, seated_status: str, late: bool
) -> list[str]:
    """Place a Main signup (unsaved or saved) under the caller's event lock."""
    decision = decide_placement(event, signup.user_id, can_seat=not late)
    fields = apply_decision(signup, decision, seated_status=seated_status, event=event)
    _on_placed(signup, event, decision)
    return fields


def _on_placed(signup: EventSignup, event: Event, decision: PlacementDecision) -> None:
    roster_id = decision.roster.pk if decision.roster is not None else None
    user_id = signup.user_id
    log.info(
        "placement_decided",
        system="events",
        subsystem="rosters",
        event_id=event.pk,
        user_id=user_id,
        roster_id=roster_id,
        placement=str(decision.placement),
        fill_tier=decision.fill_tier,
    )
    if decision.placement == RosterPlacement.MAIN:
        transaction.on_commit(
            lambda: seat_assigned.send(
                sender=EventSignup,
                signup_id=signup.pk,
                event_id=event.pk,
                roster_id=roster_id,
            )
        )


def seat_on(signup: EventSignup, roster: EventRoster | None) -> list[str]:
    """Seat the row as main on the roster, clearing its fill tier and lock."""
    signup.roster = roster
    signup.placement = RosterPlacement.MAIN
    signup.fill_tier = None
    signup.placed_at = timezone.now()
    signup.placement_locked = False
    signup.forced = False
    return list(PLACEMENT_FIELDS)


def return_placement(signup: EventSignup, event: Event) -> list[str]:
    """Seat a row coming back (reinstate, void) on the roster its gates pick.

    Awaiting sort or out of range, it is waitlisted for staff to place.
    """
    if signup.roster_id is not None:
        return seat_on(signup, signup.roster)
    decision = decide_placement(event, signup.user_id, can_seat=False)
    if decision.roster is None:
        return apply_decision(
            signup, decision, seated_status=SignupStatus.WAITLISTED, event=event
        )
    return seat_on(signup, decision.roster)


def clear_placement(signup: EventSignup) -> list[str]:
    """A row leaving the line (withdrawn, rejected, dropped, Maybe) is on no roster."""
    signup.roster = None
    signup.placement = RosterPlacement.NONE
    signup.fill_tier = None
    signup.placed_at = None
    signup.placement_locked = False
    signup.forced = False
    return list(PLACEMENT_FIELDS)


def sync_placement_from_status(signup: EventSignup, event: Event) -> list[str]:
    """Mirror status onto placement for paths that set status directly.

    A seated row the gates can't place (awaiting sort, out of range) is waitlisted.
    """
    if signup.status in SEAT_HOLDING_STATUSES:
        if signup.placement == RosterPlacement.MAIN and signup.roster_id is not None:
            return []
        return return_placement(signup, event)
    if signup.status == SignupStatus.WAITLISTED:
        if signup.placement in HELD_PLACEMENTS:
            return []
        if signup.placement == RosterPlacement.FILL and signup.roster_id is not None:
            return []
        if signup.roster_id is not None:
            return _to_fill(signup, event, locked=False)
        decision = decide_placement(event, signup.user_id, can_seat=False)
        signup.roster = decision.roster
        signup.placement = decision.placement
        signup.fill_tier = decision.fill_tier
        signup.placed_at = timezone.now()
        signup.forced = False
        return list(PLACEMENT_FIELDS)
    if signup.placement == RosterPlacement.NONE and signup.roster_id is None:
        return []
    return clear_placement(signup)


def demote_placement(signup: EventSignup, event: Event) -> list[str]:
    """Staff put the row on its roster's fill list, at its gate distance there.

    Staff-placed, so locked: promotion passes it over until staff seat it.
    """
    return _to_fill(signup, event, locked=True)


def requeue_placement(signup: EventSignup, event: Event) -> list[str]:
    """Back on its roster's fill list at its gate distance, open to promotion."""
    return _to_fill(signup, event, locked=False)


def _to_fill(
    signup: EventSignup,
    event: Event,
    *,
    locked: bool,
    roster: EventRoster | None = None,
    tier: int | None = None,
) -> list[str]:
    """None roster keeps the row's roster; None tier uses its gate distance there."""
    if roster is None or tier is None:
        rosters = event_rosters(event)
        roster = roster_of(signup, rosters) if roster is None else roster
        if tier is None:
            distances = _classify_user(event, signup.user_id, rosters).distances
            tier = distances[roster.pk] or 0
    signup.roster = roster
    signup.placement = RosterPlacement.FILL
    signup.fill_tier = tier
    signup.placed_at = timezone.now()
    signup.placement_locked = locked
    signup.forced = False
    return list(PLACEMENT_FIELDS)


def _promotion_candidates(
    event: Event, roster: EventRoster, *, first: bool, exclude: Collection[int]
) -> list[EventSignup]:
    on_roster = Q(roster=roster) | Q(roster__isnull=True) if first else Q(roster=roster)
    late = Q(joined_late=True) if event.state in LATE_STATES else Q()
    return list(
        EventSignup.objects.nocache()
        .filter(
            on_roster,
            event=event,
            status=SignupStatus.WAITLISTED,
            placement__in=(RosterPlacement.FILL, RosterPlacement.NONE),
            placement_locked=False,
        )
        .exclude(late)
        .exclude(pk__in=list(exclude))
        .select_related("user__base_profile")
        .in_line_order()
    )


def _allowed(event: Event, signup: EventSignup, phase: Phase) -> bool:
    if phase == "post_cull":
        return True
    if event.pre_cull_promotion == PreCullPromotion.MAIN_TIER0_ONLY:
        return signup.commitment == Commitment.MAIN and not signup.fill_tier
    return True


def _rank_among(
    signup: EventSignup, line: list[EventSignup], gone: list[EventSignup]
) -> int:
    gone_pks = {g.pk for g in gone}
    ahead = line[: line.index(signup)]
    return 1 + sum(1 for s in ahead if s.pk not in gone_pks)


def _promote_one(
    locked: Event, signup: EventSignup, roster: EventRoster, *, cache: StandingCache
) -> EventSignup:
    signup.event = locked
    signup.waitlist_position = None
    result = evaluate_signup(
        locked, signup.user, for_staff_placement=True, standing_cache=cache
    )
    stamped = stamp_eligibility(signup, result)
    decided = EligibilityResult() if signup.staff_placed else result
    signup.status = ready_check_promotion_status(
        locked, _decide_signup_status(locked, decided), signup
    )
    placed = seat_on(signup, roster)
    _roster_add_if_joins(signup)
    signup.save(
        update_fields=["status", "waitlist_position", *stamped, *placed, "updated_at"]
    )
    invalidate_after_commit(signup)
    return signup


def fill_open_seats(
    roster: EventRoster,
    *,
    phase: Phase,
    cause: SignupLedgerEntry | None = None,
    actor: SignupActor | None = None,
    exclude: Collection[int] = (),
) -> list[EventSignup]:
    """Promote fill-list members into the roster's open general seats.

    Line order (fill tier, then line, reordered by org standing) decides who goes
    first. Before the cull, ``main_tier0_only`` promotes only Main RSVPs on tier 0.
    Locked, awaiting-sort and out-of-range rows are never touched.
    """
    locked = lock_event(roster.event)
    rosters = event_rosters(locked)
    first = roster.pk == rosters[0].pk
    specials = special_seat_count(roster)
    if specials:
        vacate_departed_seats(roster, first=first)
    free = open_general_seats(locked, roster, first=first, specials=specials)
    if free == 0:
        return []
    line = _promotion_candidates(locked, roster, first=first, exclude=exclude)
    if not line:
        return []
    cache = StandingCache()
    ordered = sorted(
        standing.promotion_order(locked, line, cache=cache),
        key=lambda s: s.fill_tier or 0,
    )
    correlation_id = cause.correlation_id if cause is not None else ""
    promoter = actor or SignupActor.system(correlation_id=correlation_id)
    in_roll_call = locked.state == EventState.ROLL_CALL
    promoted: list[EventSignup] = []
    for candidate in ordered:
        if free is not None and free <= 0:
            break
        if not _allowed(locked, candidate, phase):
            continue
        before = snapshot(
            candidate, waitlist_rank=_rank_among(candidate, line, promoted)
        )
        promoted.append(_promote_one(locked, candidate, roster, cache=cache))
        if free is not None:
            free -= 1
        record_signup_change(
            event=locked,
            subject=candidate.user,
            actor=promoter,
            action=SignupAction.PROMOTED,
            signup=candidate,
            before=before,
            after=snapshot(candidate, waitlist_rank=None),
            caused_by=cause,
            correlation_id=correlation_id,
        )
        if in_roll_call:
            enrol_signup_if_live(candidate, actor=promoter)
        _on_promoted(candidate, locked, roster)
    if promoted:
        invalidate_after_commit(locked)
    return promoted


def vacate_departed_seats(roster: EventRoster, *, first: bool) -> list[EventRosterSeat]:
    """Empty the special seats whose occupant no longer holds a seat on the roster."""
    on_roster = (
        Q(signup__roster=roster) | Q(signup__roster__isnull=True)
        if first
        else Q(signup__roster=roster)
    )
    stale = list(
        EventRosterSeat.objects.nocache()
        .filter(roster=roster, signup__isnull=False)
        .exclude(Q(signup__status__in=SEAT_HOLDING_STATUSES) & on_roster)
    )
    for seat in stale:
        signup_id = seat.signup_id
        empty_seat(seat)
        log.info(
            "seat_vacated",
            system="events",
            subsystem="rosters",
            event_id=roster.event_id,
            roster_id=roster.pk,
            seat_id=seat.pk,
            signup_id=signup_id,
        )
    return stale


def vacate_seats_of(signups: Collection[EventSignup]) -> None:
    """Empty the departed rows' special seats where no refill runs to do it."""
    for seat in EventRosterSeat.objects.nocache().filter(signup__in=list(signups)):
        empty_seat(seat)


def empty_seat(seat: EventRosterSeat) -> None:
    seat.signup = None
    seat.granted_by = None
    seat.granted_at = None
    seat.save(update_fields=["signup", "granted_by", "granted_at"])


def _on_promoted(signup: EventSignup, event: Event, roster: EventRoster) -> None:
    signup_id, event_id, roster_id = signup.pk, event.pk, roster.pk
    log.info(
        "seat_promoted",
        system="events",
        subsystem="rosters",
        event_id=event_id,
        signup_id=signup_id,
        roster_id=roster_id,
    )
    transaction.on_commit(
        lambda: signup_promoted.send(
            sender=EventSignup,
            signup_id=signup_id,
            event_id=event_id,
            roster_id=roster_id,
        )
    )


def refill_event(
    event: Event,
    *,
    cause: SignupLedgerEntry | None,
    actor: SignupActor | None = None,
    phase: Phase = "pre_cull",
    exclude: Collection[int] = (),
) -> list[EventSignup]:
    """Fill every roster's open seats; the event lock is taken first."""
    locked = lock_event(event)
    promoted: list[EventSignup] = []
    for roster in event_rosters(locked):
        roster.event = locked
        promoted += fill_open_seats(
            roster, phase=phase, cause=cause, actor=actor, exclude=exclude
        )
    return promoted


def release_and_refill(
    signup: EventSignup,
    *,
    prior_status: str,
    prior_roster_id: int | None,
    cause: SignupLedgerEntry | None,
    actor: SignupActor | None = None,
    exclude: Collection[int] = (),
) -> list[EventSignup]:
    """After a row left its seat (already saved), refill the event's rosters."""
    if prior_status not in SEAT_HOLDING_STATUSES:
        return []
    signup_id, event_id = signup.pk, signup.event_id
    log.info(
        "seat_released",
        system="events",
        subsystem="rosters",
        event_id=event_id,
        signup_id=signup_id,
        roster_id=prior_roster_id,
        prior_status=prior_status,
    )
    transaction.on_commit(
        lambda: seat_released.send(
            sender=EventSignup,
            signup_id=signup_id,
            event_id=event_id,
            roster_id=prior_roster_id,
        )
    )
    return refill_event(signup.event, cause=cause, actor=actor, exclude=exclude)
