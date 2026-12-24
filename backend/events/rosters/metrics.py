"""Member values that roster gates measure."""

from collections.abc import Callable
from dataclasses import dataclass

from django.conf import settings
from django.db.models import Prefetch

from common.game import GameType
from org.models import OrgUser, OrgUserGameMmr
from org.models_profiles import PlayerDotaProfile


@dataclass(frozen=True)
class GateMetric:
    key: str
    label: str
    default_unit: str
    resolve: Callable[[OrgUser], int | None]


def _dota_profile(org_user: OrgUser) -> PlayerDotaProfile | None:
    try:
        return org_user.dota_profile
    except PlayerDotaProfile.DoesNotExist:
        return None


def _verified_mmr(org_user: OrgUser) -> int | None:
    if not org_user.has_active_dota_mmr:
        return None
    for row in org_user.game_mmrs.all():
        if row.game_type == GameType.DOTA2 and row.mmr:
            return row.mmr
    return None


def _reported_mmr(org_user: OrgUser) -> int | None:
    profile = _dota_profile(org_user)
    return profile.mmr if profile is not None else None


def _effective_mmr(org_user: OrgUser) -> int | None:
    verified = _verified_mmr(org_user)
    return verified if verified is not None else _reported_mmr(org_user)


def _battle_cup_tier(org_user: OrgUser) -> int | None:
    profile = _dota_profile(org_user)
    return profile.battle_cup_tier if profile is not None else None


def medal_ordinal(medal: str) -> int | None:
    """1-based rank of a medal; a bare tier name ("Legend") counts as its first star."""
    names = list(settings.DOTA_MEDAL_MMR_RANGES)
    medal = medal.strip()
    if not medal:
        return None
    if medal in names:
        return names.index(medal) + 1
    for index, name in enumerate(names):
        if name.split(" ")[0] == medal:
            return index + 1
    return None


def _medal_ordinal(org_user: OrgUser) -> int | None:
    profile = _dota_profile(org_user)
    return medal_ordinal(profile.rank_medal) if profile is not None else None


GATE_METRICS: dict[str, GateMetric] = {
    metric.key: metric
    for metric in (
        GateMetric("dota_mmr_verified", "Verified Dota MMR", "mmr", _verified_mmr),
        GateMetric("dota_mmr_reported", "Reported Dota MMR", "mmr", _reported_mmr),
        GateMetric(
            "dota_mmr_effective",
            "Dota MMR (verified, else reported)",
            "mmr",
            _effective_mmr,
        ),
        GateMetric("dota_battle_cup_tier", "Battle cup tier", "tier", _battle_cup_tier),
        GateMetric("dota_medal_ordinal", "Dota medal", "medal", _medal_ordinal),
    )
}


def resolve_metric(key: str, org_user: OrgUser | None) -> int | None:
    metric = GATE_METRICS.get(key)
    if metric is None or org_user is None:
        return None
    return metric.resolve(org_user)


def gate_org_user(organization_id: int | None, user_id: int) -> OrgUser | None:
    """The member's org row with everything the metrics read, in one round trip set."""
    if organization_id is None:
        return None
    return (
        OrgUser.objects.nocache()
        .select_related("dota_profile")
        .prefetch_related(
            Prefetch("game_mmrs", queryset=OrgUserGameMmr.objects.nocache())
        )
        .filter(organization_id=organization_id, user_id=user_id)
        .first()
    )
