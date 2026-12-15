"""Staff fill a held signup's missing Friend ID from the approval list."""

from django.db import transaction

from app.models import CustomUser
from events.eligibility import (
    claim_friend_id,
    precheck_friend_id,
    recheck_signup,
    refresh_unmet_requirements,
)
from events.models import EventSignup
from org.models import OrgUser
from telemetry.logging import get_logger
from user.steam_verification.permissions import can_verify_steam_account

log = get_logger(__name__)


def staff_set_friend_id(
    signup: EventSignup, fid: str, *, actor: CustomUser
) -> EventSignup:
    """Store ``fid`` on the signup's user when they have none, then restamp
    their open signups' reasons. Status is left to the admission flow.

    Raises ValidationError with the friend-ID codes of ``claim_friend_id``.
    Call outside any atomic block: an actor who cannot vouch pays the Steam
    lookup.
    """
    user = signup.user
    event = signup.event
    if can_verify_steam_account(actor, user) is None:
        precheck_friend_id(fid, user, budget_user=actor)
    stored = claim_friend_id(user, fid, event=event, verified_by=actor)
    with transaction.atomic():
        org_user = (
            OrgUser.objects.nocache()
            .active()
            .filter(user_id=user.pk, organization_id=event.organization_id)
            .first()
        )
        if org_user is not None:
            refresh_unmet_requirements(org_user)
        else:
            recheck_signup(signup)
    log.info(
        "signup_friend_id_set_by_staff",
        system="events",
        subsystem="services",
        tags=["events", "signup"],
        tags_csv="events,signup",
        actor_id=actor.pk,
        user_id=user.pk,
        event_id=event.pk,
        signup_id=signup.pk,
        written=stored is not None,
        verified=user.steam_account_verified,
    )
    return signup
