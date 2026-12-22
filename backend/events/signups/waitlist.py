"""The waitlist: line positions, promotion into free seats, and demotion."""

from django.db import models, transaction
from django.db.models import Q

from app.cache_utils import invalidate_after_commit
from events import discord as events_discord
from events.constants import EventState, SignupAction, SignupStatus
from events.eligibility import evaluate_signup, stamp_eligibility
from events.eligibility_contract.reasons import EligibilityResult
from events.models import Event, EventSignup, SignupLedgerEntry
from events.ready_check_constants import REMOVED_SIGNUP_STATUSES
from events.ready_check_core import enrol_signup_if_live, ready_check_promotion_status
from events.roster import _roster_add_if_joins, _roster_remove_if_left
from events.signup_windows import LATE_STATES
from events.signups.capacity import has_free_seat, lock_event
from events.signups.ledger import SignupActor, record_signup_change, snapshot
from events.signups.line import restamp_to_back
from events.signups.recording import _ranked_snapshot, _record_leaf, _require_reason
from events.signups.requirements import _decide_signup_status
from events.signups.reread import _reread_signup
from org.standing import api as standing
from org.standing.cache import StandingCache


def _next_waitlist_position(event: Event) -> int:
    max_pos = (
        EventSignup.objects.nocache()
        .filter(event=event, status=SignupStatus.WAITLISTED)
        .aggregate(max_pos=models.Max("waitlist_position"))["max_pos"]
    )
    return (max_pos or 0) + 1


def _promote_one(
    locked: Event, signup: EventSignup, *, cache: StandingCache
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
    _roster_add_if_joins(signup)
    signup.save(update_fields=["status", "waitlist_position", *stamped, "updated_at"])
    invalidate_after_commit(signup)
    return signup


def _promote_from_waitlist(
    event: Event,
    *,
    cause: SignupLedgerEntry | None,
    actor: SignupActor | None = None,
) -> list[EventSignup]:
    """Promote waitlisted signups into every free seat, in line order as
    reordered by the org's standing tracks.

    Promotions are recorded as system rows unless ``actor`` names who caused
    them (a ready check operator)."""
    locked = lock_event(event)
    promoted: list[EventSignup] = []
    if has_free_seat(locked):
        # Late sign-ups wait for staff while roll call or the event runs.
        late = Q(joined_late=True) if locked.state in LATE_STATES else Q()
        candidates = list(
            EventSignup.objects.nocache()
            .filter(event=locked, status=SignupStatus.WAITLISTED)
            .exclude(late)
            .select_related("user__base_profile")
            .in_line_order()
        )
        cache = StandingCache()
        correlation_id = cause.correlation_id if cause is not None else ""
        promoter = actor or SignupActor.system(correlation_id=correlation_id)
        in_roll_call = locked.state == EventState.ROLL_CALL
        for candidate in standing.promotion_order(locked, candidates, cache=cache):
            if not has_free_seat(locked):
                break
            before = snapshot(
                candidate, waitlist_rank=_rank_among(candidate, candidates, promoted)
            )
            promoted.append(_promote_one(locked, candidate, cache=cache))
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
    if promoted:
        invalidate_after_commit(locked)
    return promoted


def _rank_among(
    signup: EventSignup, line: list[EventSignup], gone: list[EventSignup]
) -> int:
    gone_pks = {g.pk for g in gone}
    ahead = line[: line.index(signup)]
    return 1 + sum(1 for s in ahead if s.pk not in gone_pks)


@transaction.atomic
def demote_to_waitlist(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    """Move an active signup to the end of the waitlist. Staff fill the freed
    seat by hand; nobody is promoted."""
    _reread_signup(signup)
    if signup.status in (*REMOVED_SIGNUP_STATUSES, SignupStatus.WAITLISTED):
        raise ValueError(f"Cannot demote signup in '{signup.status}' status.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.DEMOTED, reason=reason
    )
    lock_event(signup.event)
    before = snapshot(signup, waitlist_rank=None)
    signup.status = SignupStatus.WAITLISTED
    signup.waitlist_position = _next_waitlist_position(signup.event)
    restamped = restamp_to_back(signup, reason="demote")
    signup.save(update_fields=["status", "waitlist_position", *restamped, "updated_at"])
    _roster_remove_if_left(signup)
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.DEMOTED,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup
