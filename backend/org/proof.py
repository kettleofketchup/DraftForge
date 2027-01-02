"""Staff validation of a member's skill proof (rank medal, battle cup tier, MMR)."""

from __future__ import annotations

import datetime
from enum import StrEnum

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from common.game import GameType
from org.mmr import clear_dota_mmr_verification, mark_org_mmr_verified
from org.models import OrgUser, OrgUserGameMmr
from org.models_profiles import PlayerDotaProfile
from telemetry.logging import get_logger

log = get_logger(__name__)


class ProofMetric(StrEnum):
    MMR = "mmr"
    RANK_MEDAL = "rank_medal"
    BATTLECUP_TIER = "battlecup_tier"


class ProofError(ValueError):
    pass


class ProofConflict(ProofError):
    """The evidence changed since staff looked at it."""


_PROFILE_PROOF: dict[ProofMetric, tuple[str, str, str]] = {
    ProofMetric.RANK_MEDAL: (
        "rank_proof_validated_at",
        "rank_proof_validated_by",
        "rank_screenshot",
    ),
    ProofMetric.BATTLECUP_TIER: (
        "battlecup_proof_validated_at",
        "battlecup_proof_validated_by",
        "battlecup_screenshot",
    ),
}


def proof_status(
    org_user: OrgUser, profile: PlayerDotaProfile | None
) -> dict[str, datetime.datetime | None]:
    return {
        ProofMetric.MMR: org_user.dota_mmr_last_verified
        if org_user.has_active_dota_mmr
        else None,
        ProofMetric.RANK_MEDAL: profile.rank_proof_validated_at if profile else None,
        ProofMetric.BATTLECUP_TIER: profile.battlecup_proof_validated_at
        if profile
        else None,
    }


def _set_profile_proof(
    org_user: OrgUser,
    metric: ProofMetric,
    valid: bool,
    actor: CustomUser,
    screenshot: str | None,
) -> PlayerDotaProfile:
    at_field, by_field, evidence = _PROFILE_PROOF[metric]
    with transaction.atomic():
        profile = (
            PlayerDotaProfile.objects.nocache()
            .select_for_update()
            .filter(org_user=org_user)
            .first()
        )
        if valid and (profile is None or not getattr(profile, evidence)):
            raise ProofError("There is no screenshot to validate.")
        if (
            valid
            and screenshot is not None
            and getattr(profile, evidence) != screenshot
        ):
            raise ProofConflict("The screenshot changed. Reload it before validating.")
        if profile is None:
            return PlayerDotaProfile(org_user=org_user)
        setattr(profile, at_field, timezone.now() if valid else None)
        setattr(profile, by_field, actor if valid else None)
        profile.save(update_fields=[at_field, by_field])
        invalidate_after_commit(profile, org_user)
    return profile


def set_proof(
    org_user: OrgUser,
    metric: ProofMetric,
    *,
    valid: bool,
    actor: CustomUser,
    screenshot: str | None = None,
) -> dict[str, datetime.datetime | None]:
    """Validate or invalidate one proof; the caller re-checks eligibility.

    ``screenshot`` is the evidence staff saw; validating fails with
    ``ProofConflict`` when the member has replaced it since.
    """
    if metric == ProofMetric.MMR:
        if valid:
            has_mmr = (
                OrgUserGameMmr.objects.nocache()
                .filter(org_user=org_user, game_type=GameType.DOTA2, mmr__gt=0)
                .exists()
            )
            if not has_mmr:
                raise ProofError("There is no MMR to verify.")
            mark_org_mmr_verified(org_user, GameType.DOTA2, actor)
        else:
            clear_dota_mmr_verification(org_user, actor)
        profile = PlayerDotaProfile.objects.nocache().filter(org_user=org_user).first()
    else:
        profile = _set_profile_proof(org_user, metric, valid, actor, screenshot)
    log.info(
        "proof_validated",
        system="org",
        subsystem="proof",
        org_id=org_user.organization_id,
        user_id=org_user.user_id,
        metric=str(metric),
        valid=valid,
        actor_id=actor.pk,
    )
    return proof_status(org_user, profile)
