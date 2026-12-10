"""How a signup step is written to the signup ledger."""

from collections.abc import Sequence
from typing import Any

from app.models import CustomUser
from events.constants import ActorRole, SignupAction, SignupMeans
from events.models import Event, EventSignup, SignupLedgerEntry
from events.schemas import SignupSnapshot
from events.signups.ledger import (
    SignupActor,
    record_signup_change,
    require_staff_reason,
    snapshot,
)
from events.signups.line import waitlist_rank


def _require_reason(
    signup: EventSignup,
    *,
    actor: SignupActor,
    action: SignupAction,
    reason: str,
) -> str:
    return require_staff_reason(
        event_id=signup.event_id,
        policy=signup.event.staff_reason_policy,
        actor=actor,
        subject_id=signup.user_id,
        action=action,
        from_status=signup.status,
        reason=reason,
    )


def _record_leaf(
    signup: EventSignup,
    *,
    event: Event,
    actor: SignupActor,
    action: SignupAction,
    before: SignupSnapshot | None,
    after: SignupSnapshot | None = None,
    extra: dict[str, Any] | None = None,
    reason: str = "",
    rules_overridden: Sequence[str] = (),
    correlation_id: str = "",
    caused_by: SignupLedgerEntry | None = None,
) -> SignupLedgerEntry:
    return record_signup_change(
        event=event,
        subject=signup.user,
        actor=actor,
        action=action,
        signup=signup,
        before=before,
        after=after or snapshot(signup, extra=extra),
        reason=reason,
        rules_overridden=rules_overridden,
        caused_by=caused_by,
        correlation_id=correlation_id,
    )


def _ranked_snapshot(signup: EventSignup) -> SignupSnapshot:
    return snapshot(signup, waitlist_rank=waitlist_rank(signup))


def _by_member(actor: SignupActor) -> bool:
    return actor.role == ActorRole.MEMBER


def _staff_or_system_actor(user: CustomUser | None) -> SignupActor:
    if user is None:
        return SignupActor.system()
    return SignupActor(user=user, role=ActorRole.STAFF, means=SignupMeans.WEB)
