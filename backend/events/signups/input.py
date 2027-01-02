"""Signup input: the profile fields a signup form writes (web and Discord)."""

import re
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError

from app.models import GameType
from common.cache_utils import invalidate_after_commit
from discordbot.signups.delivery import clear_signup_success_gates
from events.eligibility import (
    claim_friend_id,
    friend_id_replaceable,
    refresh_unmet_requirements,
    validate_friend_id,
)
from events.models import Event
from events.schemas import DotaModalConfig
from org.models_profiles import PlayerDotaProfile
from telemetry.logging import get_logger
from user.models import PositionsModel

if TYPE_CHECKING:
    from events.schemas import SignupInputPatch
    from org.models import OrgUser

logger = get_logger(__name__)


RANK_STATUS_DISALLOWED_MESSAGES = {
    "active": "This event does not accept active MMR signups.",
    "previous": "This event does not accept previous-rank signups.",
    "never": "This event does not accept Battle Cup–only signups.",
}

SCREENSHOT_URL_RE = re.compile(r"^https?://.+\.(png|jpe?g|webp)(\?.*)?$", re.IGNORECASE)

SCREENSHOT_BAD_URL_MESSAGE = "Screenshot must be a direct .png/.jpg/.jpeg/.webp URL."


def clear_signup_dedup_state(event_id: int) -> dict[str, int]:
    return clear_signup_success_gates(event_id)


def _validate_screenshot_url(url: str | None) -> None:
    if url and not SCREENSHOT_URL_RE.match(url):
        raise ValidationError(SCREENSHOT_BAD_URL_MESSAGE, code="screenshot_bad_url")


def apply_signup_input(
    *, org_user: "OrgUser", event: Event, patch: "SignupInputPatch"
) -> "PlayerDotaProfile | None":
    """Idempotently write any provided fields onto the OrgUser's PlayerDotaProfile.

    Used by both the web `/signup/` endpoint and the Discord adapters so the
    write path is identical. Per-field branches:
      - steam_account_id: validate_friend_id (digits, range, site-wide
        uniqueness, never replaces a set ID unless Steam reported it as not
        found), then fills or replaces CustomUser.steam_account_id.
      - positions: priorities dict or list[int] of roles; writes pos_1..pos_5
        booleans and CustomUser.positions priorities.
      - rank_status: validated against event.allow_* flags on Dota events.
      - rank_medal, battle_cup_tier: written as-is.
      - rank_screenshot, battlecup_screenshot: URL shape validated, then written.

    Contract:
      - Fields not in `patch` are not touched (partial-patch semantics).
      - Multiple calls with the same `patch` are safe (idempotent).
      - Returns the PlayerDotaProfile when `patch` had any set fields, or
        None if `patch` was empty.
      - Cacheops invalidation is registered via invalidate_after_commit,
        which schedules via transaction.on_commit when a transaction is
        active and fires immediately otherwise. Do NOT wrap in an outer
        transaction.on_commit.
    """
    set_fields = patch.model_dump(exclude_unset=True)
    if not set_fields:
        return None

    user = org_user.user
    if "steam_account_id" in set_fields:
        validate_friend_id(
            set_fields["steam_account_id"],
            user,
            allow_change=friend_id_replaceable(user),
        )
    profile, _ = PlayerDotaProfile.objects.get_or_create(org_user=org_user)
    if "positions" in set_fields:
        # Two accepted input shapes (normalized to per-role priorities here):
        #   - dict {carry, mid, offlane, soft_support, hard_support} each 0..5
        #     (web modal — preserves real user-picked priorities)
        #   - list[int] in {1..5} (Discord adapter): slot order encodes
        #     priority. The Discord UI presents three sequential Selects
        #     ("1st choice / 2nd choice / 3rd choice") that emit role numbers
        #     in the order picked, e.g. [1, 3, 5] means "carry is 1st pick,
        #     offlane is 2nd, hard support is 3rd". We map list index + 1 →
        #     priority (Favorite → Can play → If team needs → I would rather
        #     not → Least Favorite), capping at 5. Duplicate role numbers
        #     keep their earliest slot.
        # Mapping role → pos_N: carry=1, mid=2, offlane=3, soft_support=4,
        # hard_support=5. PlayerDotaProfile.pos_N stays binary; the priorities
        # land on CustomUser.positions (PositionsModel).
        raw = set_fields["positions"]
        if isinstance(raw, dict):
            priorities = {
                "carry": int(raw.get("carry", 0) or 0),
                "mid": int(raw.get("mid", 0) or 0),
                "offlane": int(raw.get("offlane", 0) or 0),
                "soft_support": int(raw.get("soft_support", 0) or 0),
                "hard_support": int(raw.get("hard_support", 0) or 0),
            }
        else:
            _ROLE_BY_NUM = {
                1: "carry",
                2: "mid",
                3: "offlane",
                4: "soft_support",
                5: "hard_support",
            }
            priorities = {
                "carry": 0,
                "mid": 0,
                "offlane": 0,
                "soft_support": 0,
                "hard_support": 0,
            }
            for slot_idx, role_num in enumerate(raw or []):
                role = _ROLE_BY_NUM.get(role_num)
                if role and priorities[role] == 0:
                    priorities[role] = min(slot_idx + 1, 5)

        profile.pos_1 = priorities["carry"] > 0
        profile.pos_2 = priorities["mid"] > 0
        profile.pos_3 = priorities["offlane"] > 0
        profile.pos_4 = priorities["soft_support"] > 0
        profile.pos_5 = priorities["hard_support"] > 0

        # Write priorities to the user's main PositionsModel so the
        # edit-profile page reflects them. Auto-create the row if missing
        # (matches CustomUser.save() default).
        user_positions = user.positions
        if user_positions is None:
            user_positions = PositionsModel.objects.create()
            user.positions = user_positions
        changed = False
        for role, rating in priorities.items():
            if getattr(user_positions, role) != rating:
                setattr(user_positions, role, rating)
                changed = True
        if changed:
            user_positions.save(
                update_fields=[
                    "carry",
                    "mid",
                    "offlane",
                    "soft_support",
                    "hard_support",
                ]
            )
            invalidate_after_commit(user_positions, user)
    if "rank_status" in set_fields:
        status = set_fields["rank_status"]
        if event.game_type == GameType.DOTA2 and not DotaModalConfig.from_event(
            event
        ).allows_rank_status(status):
            raise ValidationError(
                RANK_STATUS_DISALLOWED_MESSAGES[status],
                code="rank_status_disallowed",
            )
        profile.declare_rank(status)

    if "rank_medal" in set_fields:
        profile.rank_medal = set_fields["rank_medal"] or ""

    if "battle_cup_tier" in set_fields:
        profile.battle_cup_tier = set_fields["battle_cup_tier"]

    if "rank_screenshot" in set_fields:
        _validate_screenshot_url(set_fields["rank_screenshot"])
        profile.rank_screenshot = set_fields["rank_screenshot"] or ""

    if "battlecup_screenshot" in set_fields:
        _validate_screenshot_url(set_fields["battlecup_screenshot"])
        profile.battlecup_screenshot = set_fields["battlecup_screenshot"] or ""

    if "steam_account_id" in set_fields:
        claim_friend_id(
            user,
            set_fields["steam_account_id"],
            event=event,
            allow_change=friend_id_replaceable(user),
        )
    profile.save()
    invalidate_after_commit(profile, org_user, event)
    refresh_unmet_requirements(org_user)
    logger.info(
        "signup_input_applied",
        system="events",
        subsystem="services",
        set_fields=list(set_fields.keys()),
        profile_id=profile.pk,
        org_user_id=org_user.pk,
    )
    return profile
