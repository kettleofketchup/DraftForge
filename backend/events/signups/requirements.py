"""Signup requirement checks and the status a seat-taking signup starts in."""

from app.models import CustomUser
from events.constants import SignupStatus
from events.eligibility import evaluate_signup
from events.eligibility_contract.reasons import EligibilityResult
from events.models import Event


def check_requirements(event: Event, user: CustomUser) -> bool:
    """Check if user meets event confirmation requirements."""
    return evaluate_signup(event, user, for_staff_placement=True).clean


def _decide_signup_status(event: Event, result: EligibilityResult) -> SignupStatus:
    """Status for a signup taking a seat. Auto-approve events approve (or
    confirm) eligible players and hold the rest for staff; manual-approval
    events leave everyone at RSVP."""
    if not event.auto_approve:
        return SignupStatus.RSVP
    if result.approval or result.blocking:
        return SignupStatus.PENDING_APPROVAL
    if event.auto_confirm:
        return SignupStatus.CONFIRMED
    return SignupStatus.APPROVED
