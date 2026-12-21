"""Queue the signup-time member message for signups made outside Discord."""

from uuid import uuid4

from django.db import transaction

from events.constants import SignupMeans, SignupStatus
from events.models import EventSignup
from events.signups.ledger import SignupActor
from notifications.renderers.rsvp import signup_message_key, signup_receipt
from notifications.tasks import send_signup_receipt
from telemetry.logging import get_logger

log = get_logger(__name__)


def enqueue_web_signup_receipt(signup: EventSignup, *, actor: SignupActor) -> None:
    """After commit, DM a web signup its receipt; Discord replies send their own."""
    if actor.means != SignupMeans.WEB:
        return
    event = signup.event
    tentative = signup.status == SignupStatus.TENTATIVE
    kwargs = {
        "message_key": str(signup_message_key(event, signed_up=not tentative)),
        "user_id": signup.user_id,
        "event_id": event.pk,
        "attempt_id": str(uuid4()),
        "result": "tentative" if tentative else "signed_up",
        "content": signup_receipt(event, signup.status),
    }

    def enqueue() -> None:
        send_signup_receipt.delay(**kwargs)
        log.info(
            "signup_receipt_enqueued",
            system="notifications",
            subsystem="signup_receipt",
            event_id=event.pk,
            user_id=signup.user_id,
            message_key=kwargs["message_key"],
        )

    transaction.on_commit(enqueue, robust=True)
