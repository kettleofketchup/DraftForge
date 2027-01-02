"""The waitlist: line positions and demotion. Promotion lives in events.rosters.placement."""

from django.db import transaction

from common.cache_utils import invalidate_after_commit
from events import discord as events_discord
from events.constants import SignupAction, SignupStatus
from events.models import EventSignup
from events.ready_check_constants import REMOVED_SIGNUP_STATUSES
from events.roster import _roster_remove_if_left
from events.rosters.placement import (
    demote_placement,
    next_waitlist_position,
    release_and_refill,
)
from events.signups.capacity import lock_event
from events.signups.ledger import SignupActor, snapshot
from events.signups.line import restamp_to_back
from events.signups.recording import _ranked_snapshot, _record_leaf, _require_reason
from events.signups.reread import _reread_signup


@transaction.atomic
def demote_to_waitlist(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    """Move an active signup to the end of the fill list and refill the freed
    seat from the members ahead of it; the demoted member is not re-seated."""
    _reread_signup(signup)
    if signup.status in (*REMOVED_SIGNUP_STATUSES, SignupStatus.WAITLISTED):
        raise ValueError(f"Cannot demote signup in '{signup.status}' status.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.DEMOTED, reason=reason
    )
    lock_event(signup.event)
    before = snapshot(signup, waitlist_rank=None)
    prior_status, prior_roster_id = signup.status, signup.roster_id
    signup.status = SignupStatus.WAITLISTED
    signup.waitlist_position = next_waitlist_position(signup.event)
    restamped = restamp_to_back(signup, reason="demote")
    placed = demote_placement(signup, signup.event)
    signup.save(
        update_fields=[
            "status",
            "waitlist_position",
            *restamped,
            *placed,
            "updated_at",
        ]
    )
    _roster_remove_if_left(signup)
    entry = _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.DEMOTED,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
    )
    release_and_refill(
        signup,
        prior_status=prior_status,
        prior_roster_id=prior_roster_id,
        cause=entry,
        exclude=(signup.pk,),
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup
