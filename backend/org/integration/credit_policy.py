from org.api_connections.promotion_stream import PromotionStreamError
from org.models import Organization
from org.models_promotion_policy import CreditMode, PromotionCreditPolicy
from org.models_promotion_sync import ExternalPromotionReceipt


def ensure_credit_policy(org: Organization, desired_mode: str) -> PromotionCreditPolicy:
    """Resolve settlement policy while the caller holds the organization lock."""
    if desired_mode not in CreditMode.values:
        raise PromotionStreamError("invalid_credit_mode", 400)
    policy = PromotionCreditPolicy.objects.filter(organization=org).first()
    if policy is None:
        history = ExternalPromotionReceipt.objects.filter(organization=org)
        if history.exclude(credit_mode=desired_mode).exists():
            raise PromotionStreamError("credit_mode_mismatch")
        policy = PromotionCreditPolicy.objects.create(
            organization=org, credit_mode=desired_mode
        )
    if policy.credit_mode != desired_mode:
        raise PromotionStreamError("credit_mode_mismatch")
    return policy
