"""Staff-validated proof: with ``require_validated_proof`` each skill metric the
event gates on needs proof staff validated within ``proof_max_age_days``.

Only the metrics that apply to the member's declared rank are checked. MMR
proof is the org's staff MMR verification, so it is checked without a declared
rank too; the requirements check reports the undeclared rank itself.
"""

from __future__ import annotations

import datetime

from events.eligibility.context import EvalContext
from events.eligibility.gating import GatedMetric, gated_metrics
from events.eligibility_contract.reasons import Reason, ReasonCode, Rule, Severity
from org.models import OrgUser
from org.models_profiles import PlayerDotaProfile

METRIC_LABELS: dict[GatedMetric, str] = {
    GatedMetric.MMR: "MMR",
    GatedMetric.RANK_MEDAL: "rank medal",
    GatedMetric.BATTLE_CUP: "battle cup tier",
}

_METRICS_BY_STATUS: dict[str, tuple[GatedMetric, ...]] = {
    "active": (GatedMetric.MMR, GatedMetric.RANK_MEDAL),
    "previous": (GatedMetric.RANK_MEDAL,),
    "never": (GatedMetric.BATTLE_CUP,),
}


def proof_validated_at(
    metric: GatedMetric, org_user: OrgUser, profile: PlayerDotaProfile | None
) -> datetime.datetime | None:
    if metric == GatedMetric.MMR:
        return org_user.dota_mmr_last_verified if org_user.has_active_dota_mmr else None
    if profile is None:
        return None
    if metric == GatedMetric.RANK_MEDAL:
        return profile.rank_proof_validated_at
    return profile.battlecup_proof_validated_at


def _names(metrics: list[GatedMetric]) -> str:
    labels = [METRIC_LABELS[m] for m in metrics]
    return (
        labels[0] if len(labels) == 1 else f"{', '.join(labels[:-1])} and {labels[-1]}"
    )


def _reason(
    code: ReasonCode, message: str, metrics: list[GatedMetric], days: int
) -> Reason:
    return Reason(
        code=code,
        severity=Severity.NEEDS_APPROVAL,
        rule=Rule.PROOF_REQUIRED,
        message=message,
        params={"metrics": [str(m) for m in metrics], "max_age_days": days},
    )


def check_proof(ctx: EvalContext) -> list[Reason]:
    event = ctx.event
    profile = ctx.dota_profile
    if not event.require_validated_proof or ctx.org_user is None:
        return []
    gated = gated_metrics(event)
    if profile is not None and profile.is_rank_declared:
        applies = _METRICS_BY_STATUS.get(profile.rank_status, ())
    else:
        applies = (GatedMetric.MMR,)
    metrics = [m for m in applies if m in gated]
    days = event.proof_max_age_days
    cutoff = ctx.now - datetime.timedelta(days=days)
    missing: list[GatedMetric] = []
    stale: list[GatedMetric] = []
    for metric in metrics:
        at = proof_validated_at(metric, ctx.org_user, profile)
        if at is None:
            missing.append(metric)
        elif at < cutoff:
            stale.append(metric)
    reasons: list[Reason] = []
    if missing:
        reasons.append(
            _reason(
                ReasonCode.PROOF_MISSING,
                f"Staff have not validated your {_names(missing)} proof.",
                missing,
                days,
            )
        )
    if stale:
        reasons.append(
            _reason(
                ReasonCode.PROOF_STALE,
                f"Your validated {_names(stale)} proof is older than {days} days.",
                stale,
                days,
            )
        )
    return reasons
