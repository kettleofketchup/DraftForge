from django.db import models
from django.utils import timezone


class CreditMode(models.TextChoices):
    EVENT = "event", "Event invitations"
    ORGANIZATION = "organization", "Organization contacts"


class PromotionCreditPolicy(models.Model):
    organization = models.OneToOneField(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="promotion_credit_policy",
    )
    credit_mode = models.CharField(
        max_length=16, choices=CreditMode.choices, default=CreditMode.EVENT
    )
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(credit_mode__in=CreditMode.values),
                name="promotion_policy_valid_mode",
            ),
            models.CheckConstraint(
                condition=models.Q(revision__gte=1),
                name="promotion_policy_positive_revision",
            ),
        ]
