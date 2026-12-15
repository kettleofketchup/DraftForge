"""Contributor rank for event sign-up windows, read from the contribution ledger."""

from django.db.models import Q

from org.feature_keys import FeatureKey
from org.features import org_has_feature
from org.models import OrgUser
from org.standing import ledger
from org.standing.periods import ALL_TIME, Period

_ALL_TIME = Period(start=None, end=None, label=ALL_TIME)


def is_contributor(org_user: OrgUser, *, min_points: int) -> bool:
    """Net all-time contribution points reach ``min_points``; needs the feature."""
    if not org_has_feature(org_user.organization_id, FeatureKey.CONTRIBUTIONS):
        return False
    points = ledger.total(
        org_user.organization_id,
        track="contribution",
        period=_ALL_TIME,
        where=Q(org_user=org_user),
    )
    return points >= max(min_points, 1)
