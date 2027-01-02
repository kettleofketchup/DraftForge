"""Deadlock signup handler: profile gating, modal config, modal submit.

Deadlock has no rank-flow follow-up: ``apply_modal_submit`` saves the
``PlayerDeadlockProfile`` and signs the user up directly.

CACHE GUARDRAIL (#268): ``apply_modal_submit`` saves ``PlayerDeadlockProfile``
(a CACHEOPS model) outside ``transaction.atomic``, so it must call
``invalidate_obj(profile)`` directly. Do not drop or convert it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError

from common.cache_utils import invalidate_obj
from events.discord._shared import _final_signup, _steam_friend_id_prefill
from events.eligibility import (
    claim_friend_id,
    event_requires_friend_id,
    refresh_unmet_requirements,
)
from events.models import Event
from events.schemas import DeadlockModalConfig
from org.models_profiles import PlayerDeadlockProfile
from telemetry.logging import get_logger

if TYPE_CHECKING:
    from app.models import CustomUser
    from org.models import OrgUser

# events.signups.lifecycle is imported function-local (via
# _shared._direct_signup) to avoid the events.signups.lifecycle ->
# events.discord(__init__) -> handlers cycle.

log = get_logger(__name__)


def _check_deadlock_profile_complete(org_user: OrgUser) -> bool:
    """Check if OrgUser has a complete Deadlock profile."""
    try:
        profile = org_user.deadlock_profile
        return bool(profile.rank)
    except Exception:
        return False


class DeadlockHandler:
    """Deadlock signup logic (text-field profile, no rank-flow follow-up)."""

    def profile_complete(self, org_user: OrgUser, event: Event) -> bool:
        return _check_deadlock_profile_complete(org_user)

    def prefill(self, org_user: OrgUser) -> dict:
        return {"friend_id": _steam_friend_id_prefill(org_user)}

    def modal_config(self, event: Event) -> DeadlockModalConfig:
        return DeadlockModalConfig(require_steam_id=event_requires_friend_id(event))

    def apply_modal_submit(
        self, event: Event, org_user: OrgUser, user: CustomUser, values: dict
    ) -> dict:
        def prepare() -> dict | None:
            try:
                claim_friend_id(
                    user, values.get("friend_id"), event=event, allow_change=True
                )
            except ValidationError as e:
                log.info(
                    "signup_input_rejected",
                    system="discord",
                    subsystem="interaction",
                    reason=e.code,
                )
                return {"action": "error", "message": e.messages[0]}
            profile, _ = PlayerDeadlockProfile.objects.get_or_create(org_user=org_user)
            profile.rank = values.get("deadlock_rank", "")
            profile.save()
            invalidate_obj(profile)
            refresh_unmet_requirements(org_user)
            return None

        try:
            return _final_signup(event, user, prepare=prepare)
        except ValueError as e:
            log.warning(
                "signup_rejected",
                system="discord",
                subsystem="interaction",
                reason=str(e),
            )
            return {"action": "error", "message": str(e)}
