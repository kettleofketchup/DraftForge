"""Queue the signup-time member message for signups made outside Discord."""

from uuid import uuid4

from django.db import transaction

from events.constants import Commitment, SignupMeans, SignupStatus
from events.models import EventSignup
from events.signups.ledger import SignupActor
from notifications.renderers.rsvp import (
    on_behalf_receipt,
    signup_message_key,
    signup_receipt,
)
from notifications.tasks import send_signup_receipt
from org.display_names import org_display_name
from telemetry.logging import get_logger

log = get_logger(__name__)


def enqueue_web_signup_receipt(signup: EventSignup, *, actor: SignupActor) -> None:
    """After commit, DM a web signup its receipt; Discord replies send their own.

    A member signed up by someone else is told who did it.
    """
    actor_user = actor.user
    on_behalf = actor.signs_up_other(signup.user_id)
    if actor.means != SignupMeans.WEB:
        return
    event = signup.event
    on_fill_list = (
        signup.commitment == Commitment.MAYBE
        and signup.status == SignupStatus.WAITLISTED
    )
    tentative = signup.status == SignupStatus.TENTATIVE or on_fill_list
    content = (
        on_behalf_receipt(
            event,
            signup.status,
            org_display_name(actor_user, event.organization_id),
        )
        if actor_user is not None and on_behalf
        else signup_receipt(event, signup.status, maybe=on_fill_list)
    )
    kwargs = {
        "message_key": str(signup_message_key(event, signed_up=not tentative)),
        "user_id": signup.user_id,
        "event_id": event.pk,
        "attempt_id": str(uuid4()),
        "result": "tentative" if tentative else "signed_up",
        "content": content,
    }
    if on_behalf:
        kwargs["source"] = "on_behalf"

    def enqueue() -> None:
        send_signup_receipt.delay(**kwargs)
        log.info(
            "signup_receipt_enqueued",
            system="notifications",
            subsystem="signup_receipt",
            event_id=event.pk,
            user_id=signup.user_id,
            message_key=kwargs["message_key"],
            on_behalf=on_behalf,
        )

    transaction.on_commit(enqueue, robust=True)
