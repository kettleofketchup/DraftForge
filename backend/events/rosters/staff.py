"""Staff placement onto a roster's main or fill list (RS-23), with rule-naming
override warnings (RS-38). Every staff placement path goes through ``staff_place``."""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any, Literal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from discordbot.services.discord_members import get_member_role_ids
from events import discord as events_discord
from events.constants import (
    SEAT_HOLDING_STATUSES,
    Commitment,
    EventState,
    RosterPlacement,
    SignupAction,
    SignupStatus,
)
from events.eligibility import clear_eligibility, evaluate_signup, stamp_eligibility
from events.eligibility.context import MembershipFacts
from events.eligibility_contract.reasons import EligibilityResult
from events.models import Event, EventRoster, EventRosterSeat, EventSignup
from events.ready_check_constants import REMOVED_SIGNUP_STATUSES
from events.ready_check_core import enrol_signup_if_live, ready_check_promotion_status
from events.roster import _roster_add_if_joins, _roster_remove_if_left
from events.rosters.maybe import restricted_to_maybe
from events.rosters.placement import (
    _seated_q,
    _to_fill,
    decide_placement,
    empty_seat,
    event_rosters,
    next_waitlist_position,
    open_general_seats,
    refill_event,
    release_and_refill,
    roster_capacity,
    seat_on,
    special_seat_count,
)
from events.rosters.seat_grant import (
    SEAT_NOT_ON_ROSTER_MESSAGE,
    SEAT_REMOVED_MESSAGE,
    SEAT_STATE_MESSAGE,
    SEAT_TAKEN_MESSAGE,
    SeatRefused,
    may_take_special_seat,
    require_seat_reason,
    write_seat_grant,
)
from events.rosters.violations import (
    gate_violation,
    maybe_forced_main_violation,
    maybe_special_seat_violation,
    over_capacity_violation,
    role_mismatch_violation,
)
from events.signals_rosters import seat_assigned
from events.signups.admission import NOT_ACCEPTING_MESSAGE
from events.signups.capacity import lock_event
from events.signups.ledger import SignupActor, require_staff_reason, snapshot
from events.signups.line import waitlist_rank
from events.signups.overrides import (
    OverrideRequired,
    Violation,
    org_override_settings,
    resolve_overrides,
)
from events.signups.placement import placement_violations, staff_placement_states
from events.signups.recording import _ranked_snapshot, _record_leaf
from events.signups.requirements import _decide_signup_status
from events.signups.reread import _reread_signup
from telemetry.logging import get_logger

log = get_logger(__name__)

PlaceList = Literal["main", "fill", "seat"]
EligibilityMode = Literal["new", "existing", "none"]

NOT_PLACEABLE_MESSAGE = (
    "Only members on the Sign Up list or the Waitlist can be placed."
)
NO_SEAT_SEATED_MESSAGE = (
    "No open seat on {roster}. Seat them over capacity, or move them to its Waitlist."
)
UNKNOWN_ROSTER_MESSAGE = "No roster '{key}' on this event."
NOT_SORTED_MESSAGE = "Place this member on a roster first."
NO_OPEN_SEAT_MESSAGE = "No open seat on this roster."

_PLACEABLE_STATUSES: frozenset[str] = SEAT_HOLDING_STATUSES | {SignupStatus.WAITLISTED}


@dataclass(frozen=True)
class PlacementTarget:
    roster_key: str | None
    list: PlaceList
    seat_id: int | None = None
    force_main: bool = False


@dataclass(frozen=True)
class PlacementFacts:
    membership: MembershipFacts | None
    role_ids: frozenset[str] | None


@dataclass(frozen=True)
class PlacementPlan:
    roster: EventRoster
    placement: RosterPlacement
    seat: EventRosterSeat | None
    forced: bool
    lock: bool
    violations: list[Violation]
    changed: bool
    fallback: bool = False


@dataclass(frozen=True)
class StaffPlacementResult:
    signup: EventSignup
    plan: PlacementPlan
    overridden: list[str]
    prompted: list[str]


def seat_role_ids(
    event: Event, user: CustomUser, seat: EventRosterSeat
) -> frozenset[str] | None:
    """The member's guild roles for a role-gated seat; None when unknown.
    Calls Discord: never under the event lock."""
    if not seat.role_id:
        return None
    org = event.organization
    guild = str(org.discord_server_id or "") if org is not None else ""
    discord_id = str(user.discordId or "")
    if not guild or not discord_id:
        return None
    roles = get_member_role_ids(guild, discord_id, network=True)
    if roles is None:
        return None
    return roles.role_ids if roles.in_guild else frozenset()


def collect_violations(
    event: Event,
    signup: EventSignup | None,
    user: CustomUser,
    *,
    actor: SignupActor,
    facts: PlacementFacts,
    eligibility: EligibilityMode,
    seating: list[Violation],
) -> list[Violation]:
    """Eligibility violations first, then seating, in the 409 body's order."""
    if eligibility == "none":
        return list(seating)
    if eligibility == "existing":
        if signup is not None and signup.staff_placed:
            return list(seating)
        intent = Commitment(signup.commitment) if signup else Commitment.MAIN
        found = placement_violations(
            event,
            user,
            actor=actor.user,
            now=timezone.now(),
            membership=facts.membership,
            include_approval=False,
            include_window=False,
            intent=intent,
        )
    else:
        found = placement_violations(
            event,
            user,
            actor=actor.user,
            now=timezone.now(),
            membership=facts.membership,
        )
    return [*found, *seating]


def _by_pk(rosters: list[EventRoster], pk: int | None) -> EventRoster | None:
    return next((r for r in rosters if r.pk == pk), None)


def _current_roster(
    signup: EventSignup, rosters: list[EventRoster]
) -> EventRoster | None:
    """The row's roster; a seat-holding row with no roster is on the first."""
    found = _by_pk(rosters, signup.roster_id)
    if found is None and signup.status in SEAT_HOLDING_STATUSES:
        return rosters[0]
    return found


def _resolve_roster(
    event: Event,
    signup: EventSignup,
    target: PlacementTarget,
    rosters: list[EventRoster],
) -> EventRoster:
    if target.roster_key is not None:
        keyed = next((r for r in rosters if r.key == target.roster_key), None)
        if keyed is None:
            raise ValueError(UNKNOWN_ROSTER_MESSAGE.format(key=target.roster_key))
        return keyed
    current = _current_roster(signup, rosters)
    if current is not None:
        return current
    decided = decide_placement(event, signup.user_id, can_seat=False).roster
    resolved = _by_pk(rosters, decided.pk if decided is not None else None)
    if resolved is None:
        raise ValueError(NOT_SORTED_MESSAGE)
    return resolved


def _occupied(event: Event, roster: EventRoster, *, first: bool) -> int:
    general = (
        EventSignup.objects.nocache()
        .filter(Q(event=event) & _seated_q(roster, first))
        .exclude(roster_seat__roster=roster)
        .count()
    )
    return general + special_seat_count(roster)


def _on_fill_of(signup: EventSignup, roster: EventRoster) -> bool:
    return (
        signup.status == SignupStatus.WAITLISTED
        and signup.placement == RosterPlacement.FILL
        and signup.roster_id == roster.pk
    )


def _unchanged(roster: EventRoster, placement: RosterPlacement) -> PlacementPlan:
    return PlacementPlan(
        roster=roster,
        placement=placement,
        seat=None,
        forced=False,
        lock=False,
        violations=[],
        changed=False,
    )


def _plan_fill(
    event: Event, signup: EventSignup, roster: EventRoster, *, fallback: bool
) -> PlacementPlan:
    lock = restricted_to_maybe(event, signup.user_id) if fallback else True
    gate = gate_violation(event.organization_id, signup.user_id, roster)
    return PlacementPlan(
        roster=roster,
        placement=RosterPlacement.FILL,
        seat=None,
        forced=False,
        lock=lock,
        violations=[gate] if gate is not None else [],
        changed=True,
        fallback=fallback,
    )


def _plan_main(
    event: Event,
    signup: EventSignup,
    roster: EventRoster,
    *,
    forced: bool,
    over_capacity: Violation | None,
) -> PlacementPlan:
    violations: list[Violation] = []
    gate = gate_violation(event.organization_id, signup.user_id, roster)
    if gate is not None:
        violations.append(gate)
    if over_capacity is not None:
        violations.append(over_capacity)
    if signup.commitment == Commitment.MAYBE:
        violations.append(maybe_forced_main_violation(roster))
    return PlacementPlan(
        roster=roster,
        placement=RosterPlacement.MAIN,
        seat=None,
        forced=forced,
        lock=True,
        violations=violations,
        changed=True,
    )


def _plan_seat(
    event: Event,
    signup: EventSignup,
    roster: EventRoster,
    target: PlacementTarget,
    *,
    rosters: list[EventRoster],
    facts: PlacementFacts,
) -> PlacementPlan:
    seat = (
        EventRosterSeat.objects.select_for_update()
        .nocache()
        .filter(pk=target.seat_id, roster_id=roster.pk)
        .first()
        if target.seat_id is not None
        else None
    )
    if seat is None:
        raise SeatRefused(SEAT_NOT_ON_ROSTER_MESSAGE)
    seat.roster = roster
    if seat.signup_id == signup.pk:
        return PlacementPlan(
            roster=roster,
            placement=RosterPlacement.MAIN,
            seat=seat,
            forced=False,
            lock=True,
            violations=[],
            changed=False,
        )
    if seat.signup_id is not None:
        raise SeatRefused(SEAT_TAKEN_MESSAGE)
    violations: list[Violation] = []
    current = _current_roster(signup, rosters)
    already_here = (
        signup.status in SEAT_HOLDING_STATUSES
        and current is not None
        and current.pk == roster.pk
    )
    if not already_here:
        gate = gate_violation(event.organization_id, signup.user_id, roster)
        if gate is not None:
            violations.append(gate)
    role = role_mismatch_violation(seat, facts.role_ids)
    if role is not None:
        violations.append(role)
    if not may_take_special_seat(signup, seat):
        violations.append(maybe_special_seat_violation(seat))
    return PlacementPlan(
        roster=roster,
        placement=RosterPlacement.MAIN,
        seat=seat,
        forced=False,
        lock=True,
        violations=violations,
        changed=True,
    )


def plan_staff_placement(
    event: Event,
    signup: EventSignup,
    target: PlacementTarget,
    *,
    rosters: list[EventRoster],
    facts: PlacementFacts,
    require_open_seat: bool,
    approving: bool = False,
) -> PlacementPlan:
    """Where the row ends up (spec 6.3) and the seating rules that breaks.

    Approving a row that holds any seat on its roster changes only its status."""
    roster = _resolve_roster(event, signup, target, rosters)
    if target.list == "seat":
        return _plan_seat(event, signup, roster, target, rosters=rosters, facts=facts)
    first = roster.pk == rosters[0].pk
    seated = signup.status in SEAT_HOLDING_STATUSES
    special = EventRosterSeat.objects.nocache().filter(signup=signup).exists()
    current = _current_roster(signup, rosters)
    in_general_here = (
        seated and not special and current is not None and current.pk == roster.pk
    )

    if target.list == "fill":
        if (
            _on_fill_of(signup, roster)
            and signup.placement_locked
            and signup.fill_tier == 0
        ):
            return _unchanged(roster, RosterPlacement.FILL)
        return _plan_fill(event, signup, roster, fallback=False)

    if in_general_here or (approving and seated and current is not None):
        return _unchanged(roster, RosterPlacement.MAIN)
    free = open_general_seats(event, roster, first=first)
    if free is None or free > 0:
        return _plan_main(event, signup, roster, forced=False, over_capacity=None)
    if target.force_main:
        capacity = roster_capacity(event, roster, first) or 0
        over = over_capacity_violation(
            roster, capacity=capacity, seated=_occupied(event, roster, first=first)
        )
        return _plan_main(event, signup, roster, forced=True, over_capacity=over)
    if seated:
        raise ValueError(NO_SEAT_SEATED_MESSAGE.format(roster=roster.name))
    if require_open_seat:
        raise ValueError(NO_OPEN_SEAT_MESSAGE)
    if _on_fill_of(signup, roster):
        return _unchanged(roster, RosterPlacement.FILL)
    return _plan_fill(event, signup, roster, fallback=True)


def _check_placeable(
    event: Event, signup: EventSignup, target: PlacementTarget, *, check_state: bool
) -> None:
    if target.list == "seat":
        if check_state and event.state not in staff_placement_states(event):
            raise SeatRefused(SEAT_STATE_MESSAGE)
        if signup.status in REMOVED_SIGNUP_STATUSES:
            raise SeatRefused(SEAT_REMOVED_MESSAGE)
        return
    if check_state and event.state not in staff_placement_states(event):
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    if signup.status in REMOVED_SIGNUP_STATUSES:
        raise ValueError(NOT_PLACEABLE_MESSAGE)
    if target.list in ("main", "fill") and signup.status not in _PLACEABLE_STATUSES:
        raise ValueError(NOT_PLACEABLE_MESSAGE)


def _resolve(
    event: Event,
    signup: EventSignup,
    target: PlacementTarget,
    violations: list[Violation],
    *,
    actor: SignupActor,
    reason: str,
    acknowledged: Collection[str],
) -> tuple[list[str], list[str]]:
    org_settings = (
        org_override_settings(event.organization_id) if event.organization_id else None
    )
    try:
        result = resolve_overrides(
            violations,
            org_settings=org_settings,
            acknowledged=acknowledged,
            reason=reason,
        )
    except OverrideRequired as exc:
        log.info(
            "staff_placement_override_required",
            system="events",
            subsystem="rosters",
            event_id=event.pk,
            signup_id=signup.pk,
            actor_id=actor.user.pk if actor.user is not None else None,
            codes=[v.code for v in exc.violations],
            blocked=exc.blocked,
            roster_key=target.roster_key,
            list=target.list,
        )
        raise
    return result.overridden, result.prompted


def _main_status(event: Event, signup: EventSignup) -> list[str]:
    """A waitlisted row seated by staff gets the status promotion would give it."""
    if signup.status != SignupStatus.WAITLISTED:
        return []
    result = evaluate_signup(event, signup.user, for_staff_placement=True)
    stamped = stamp_eligibility(signup, result)
    decided = EligibilityResult() if signup.staff_placed else result
    signup.status = ready_check_promotion_status(
        event, _decide_signup_status(event, decided), signup
    )
    signup.waitlist_position = None
    return ["status", "waitlist_position", *stamped]


def _approve_status(signup: EventSignup) -> list[str]:
    signup.status = SignupStatus.APPROVED
    signup.waitlist_position = None
    return ["status", "waitlist_position", *clear_eligibility(signup), "updated_at"]


def _apply(
    event: Event, signup: EventSignup, plan: PlacementPlan, *, action: SignupAction
) -> list[str]:
    fields: list[str] = ["updated_at"]
    if plan.placement == RosterPlacement.MAIN:
        if action == SignupAction.APPROVED:
            fields += _approve_status(signup)
        else:
            fields += _main_status(event, signup)
        fields += seat_on(signup, plan.roster)
    else:
        if signup.status != SignupStatus.WAITLISTED:
            signup.status = SignupStatus.WAITLISTED
            signup.waitlist_position = next_waitlist_position(event)
            fields += ["status", "waitlist_position"]
        fields += _to_fill(signup, event, locked=plan.lock, roster=plan.roster, tier=0)
    return _flags(signup, plan, action=action, fields=fields)


def _flags(
    signup: EventSignup,
    plan: PlacementPlan,
    *,
    action: SignupAction,
    fields: list[str],
) -> list[str]:
    signup.forced = plan.forced
    signup.placement_locked = plan.lock
    fields = [*fields, "forced", "placement_locked"]
    if not plan.fallback and action != SignupAction.APPROVED:
        signup.staff_placed = True
        fields.append("staff_placed")
    return list(dict.fromkeys(fields))


def _extra(
    target: PlacementTarget,
    plan: PlacementPlan,
    *,
    from_placement: str,
    from_roster_key: str | None,
    prompted: list[str],
    merged: dict[str, Any] | None,
) -> dict[str, Any]:
    extra: dict[str, Any] = {
        **(merged or {}),
        "roster_key": plan.roster.key,
        "list": target.list,
        "seat_id": target.seat_id,
        "force_main": target.force_main,
        "forced": plan.forced,
        "from_placement": from_placement,
        "from_roster_key": from_roster_key,
        "placement": str(plan.placement),
        "prompted": prompted,
    }
    if plan.seat is not None:
        extra["seat_kind"] = plan.seat.kind
    return extra


@transaction.atomic
def staff_place(
    signup: EventSignup,
    *,
    target: PlacementTarget,
    actor: SignupActor,
    reason: str,
    acknowledged: Collection[str],
    facts: PlacementFacts,
    action: SignupAction = SignupAction.STAFF_PLACED,
    require_open_seat: bool = False,
    eligibility: EligibilityMode = "existing",
    check_state: bool = True,
    extra: dict[str, Any] | None = None,
) -> StaffPlacementResult:
    """Place the row where staff asked (RS-23), never displacing a seated member.

    ``action=APPROVED`` always approves and records, even when the place is unchanged.
    """
    approving = action == SignupAction.APPROVED
    event = lock_event(signup.event)
    _reread_signup(signup)
    signup.event = event
    _check_placeable(event, signup, target, check_state=check_state)
    rosters = event_rosters(event)
    plan = plan_staff_placement(
        event,
        signup,
        target,
        rosters=rosters,
        facts=facts,
        require_open_seat=require_open_seat,
        approving=approving,
    )
    if not plan.changed and not approving:
        return StaffPlacementResult(signup, plan, [], [])

    violations = collect_violations(
        event,
        signup,
        signup.user,
        actor=actor,
        facts=facts,
        eligibility=eligibility,
        seating=plan.violations,
    )
    overridden, prompted = _resolve(
        event,
        signup,
        target,
        violations,
        actor=actor,
        reason=reason,
        acknowledged=acknowledged,
    )
    if plan.seat is not None:
        reason = require_seat_reason(reason)
    else:
        reason = require_staff_reason(
            event_id=event.pk,
            policy=event.staff_reason_policy,
            actor=actor,
            subject_id=signup.user_id,
            action=action,
            from_status=signup.status,
            reason=reason,
        )

    before = _ranked_snapshot(signup)
    prior_status = signup.status
    prior_roster = _current_roster(signup, rosters)
    from_placement = str(signup.placement)
    was_seated = prior_status in SEAT_HOLDING_STATUSES
    prior_seat = (
        EventRosterSeat.objects.select_for_update()
        .nocache()
        .filter(signup=signup)
        .first()
    )
    left_general = False
    if plan.seat is not None:
        fields, left_general = write_seat_grant(
            event, plan.seat, signup, granted_by=actor.user
        )
        fields = _flags(signup, plan, action=action, fields=fields)
    elif not plan.changed:
        fields = _approve_status(signup)
        if signup.roster_id is None:
            fields += seat_on(signup, plan.roster)
    else:
        if prior_seat is not None:
            empty_seat(prior_seat)
        fields = _apply(event, signup, plan, action=action)
    signup.save(update_fields=fields)
    seated = plan.placement == RosterPlacement.MAIN
    if seated:
        _roster_add_if_joins(signup)
    else:
        _roster_remove_if_left(signup)

    ledger_extra = _extra(
        target,
        plan,
        from_placement=from_placement,
        from_roster_key=prior_roster.key if prior_roster is not None else None,
        prompted=prompted,
        merged=extra,
    )
    entry = _record_leaf(
        signup,
        event=event,
        actor=actor,
        action=action,
        before=before,
        after=snapshot(signup, extra=ledger_extra, waitlist_rank=waitlist_rank(signup)),
        reason=reason,
        rules_overridden=overridden,
    )
    if seated and (approving or not was_seated) and event.state == EventState.ROLL_CALL:
        enrol_signup_if_live(signup, actor=actor)
    _log_placed(event, signup, target, plan, actor, overridden, prompted)
    left_roster = prior_roster is not None and prior_roster.pk != plan.roster.pk
    if plan.seat is not None:
        if left_general:
            refill_event(event, cause=entry, actor=actor, exclude=(signup.pk,))
    elif was_seated and (left_roster or not seated):
        release_and_refill(
            signup,
            prior_status=prior_status,
            prior_roster_id=prior_roster.pk if prior_roster is not None else None,
            cause=entry,
            actor=actor,
            exclude=(signup.pk,),
        )
    seats = [s for s in (prior_seat, plan.seat) if s is not None]
    invalidate_after_commit(signup, event, *seats)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    if seated and plan.changed:
        _send_seat_assigned(signup, event, plan.roster)
    return StaffPlacementResult(signup, plan, overridden, prompted)


def _send_seat_assigned(signup: EventSignup, event: Event, roster: EventRoster) -> None:
    signup_id, event_id, roster_id = signup.pk, event.pk, roster.pk
    transaction.on_commit(
        lambda: seat_assigned.send(
            sender=EventSignup,
            signup_id=signup_id,
            event_id=event_id,
            roster_id=roster_id,
        )
    )


def _log_placed(
    event: Event,
    signup: EventSignup,
    target: PlacementTarget,
    plan: PlacementPlan,
    actor: SignupActor,
    overridden: list[str],
    prompted: list[str],
) -> None:
    common: dict[str, Any] = {
        "system": "events",
        "subsystem": "rosters",
        "event_id": event.pk,
        "signup_id": signup.pk,
        "actor_id": actor.user.pk if actor.user is not None else None,
        "roster_key": plan.roster.key,
        "list": target.list,
        "forced": plan.forced,
    }
    if plan.seat is not None:
        common["seat_id"] = plan.seat.pk
        common["seat_kind"] = plan.seat.kind
    log.info(
        "staff_placed",
        placement=str(plan.placement),
        fallback=plan.fallback,
        status=signup.status,
        **common,
    )
    if overridden:
        log.info(
            "staff_placement_overridden",
            codes=overridden,
            prompted=prompted,
            **common,
        )
