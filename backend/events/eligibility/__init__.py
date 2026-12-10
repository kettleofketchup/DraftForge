"""Signup eligibility: an ordered registry of checks returning structured
reasons, plus the Steam ID helpers they share."""

from collections.abc import Iterable

from events.eligibility.checks.requirements import (
    REQUIREMENT_CHECKS,
    DeadlockRequirements,
    DotaRequirements,
    GameRequirements,
)
from events.eligibility.context import EvalContext
from events.eligibility.evaluate import (
    CHECKS,
    evaluate_signup,
    unmet_codes,
    unmet_requirements,
)
from events.eligibility.gating import (
    GatedMetric,
    gated_metrics,
    has_registered_steam_id,
    is_skill_gated,
)
from events.eligibility.reasons import (
    EligibilityResult,
    FixAction,
    FixKind,
    Reason,
    ReasonCode,
    Rule,
    Severity,
)
from events.eligibility.steam import (
    FRIEND_ID_MAX_LENGTH,
    STEAM_ACCOUNT_ID_RANGE,
    UNCONFIRMED_NOTICE,
    FriendIdCheck,
    admin_precheck_steam_account_id,
    apply_admin_steam_account_id,
    check_signup_friend_id,
    claim_friend_id,
    event_requires_friend_id,
    friend_id_check_needed,
    friend_id_error_status,
    friend_id_replaceable,
    precheck_friend_id,
    recheck_stored_friend_id,
    record_friend_id_lookup,
    refuse_verified_friend_id_change,
    unconfirmed_notice,
    validate_friend_id,
)
from events.eligibility.store import (
    clear_eligibility,
    eligibility_values,
    recheck_signup,
    refresh_members_eligibility,
    refresh_org_eligibility,
    refresh_unmet_requirements,
    stamp_eligibility,
)

Unmet = ReasonCode
UNMET_LABELS: dict[ReasonCode, str] = {code: code.label for code in ReasonCode}
has_steam_id = has_registered_steam_id


def unmet_labels(codes: Iterable[str]) -> list[str]:
    """Labels for stored codes; an unknown code is shown as-is."""
    return [UNMET_LABELS[Unmet(code)] if code in Unmet else code for code in codes]


__all__ = [
    "CHECKS",
    "FRIEND_ID_MAX_LENGTH",
    "REQUIREMENT_CHECKS",
    "STEAM_ACCOUNT_ID_RANGE",
    "UNCONFIRMED_NOTICE",
    "UNMET_LABELS",
    "DeadlockRequirements",
    "DotaRequirements",
    "EligibilityResult",
    "EvalContext",
    "FixAction",
    "FixKind",
    "FriendIdCheck",
    "GameRequirements",
    "GatedMetric",
    "Reason",
    "ReasonCode",
    "Rule",
    "Severity",
    "Unmet",
    "admin_precheck_steam_account_id",
    "friend_id_check_needed",
    "friend_id_error_status",
    "apply_admin_steam_account_id",
    "check_signup_friend_id",
    "claim_friend_id",
    "clear_eligibility",
    "eligibility_values",
    "evaluate_signup",
    "event_requires_friend_id",
    "friend_id_replaceable",
    "gated_metrics",
    "has_registered_steam_id",
    "has_steam_id",
    "is_skill_gated",
    "precheck_friend_id",
    "recheck_signup",
    "recheck_stored_friend_id",
    "record_friend_id_lookup",
    "refuse_verified_friend_id_change",
    "refresh_members_eligibility",
    "refresh_org_eligibility",
    "refresh_unmet_requirements",
    "stamp_eligibility",
    "unconfirmed_notice",
    "unmet_codes",
    "unmet_labels",
    "unmet_requirements",
    "validate_friend_id",
]
