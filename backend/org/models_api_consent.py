import secrets
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

CONSENT_CAPABILITIES: list[tuple[str, str]] = [
    ("mmr_pull", "MMR pull"),
    ("mmr_push", "MMR push"),
    ("promotion_push", "Promotion push"),
]
OPEN_CHALLENGE_STATES: list[str] = ["queued", "sending", "delivered"]
DESTINATION_KINDS: list[tuple[str, str]] = [
    ("origin", "Origin"),
    ("domain", "Registrable domain"),
]


def new_connection_public_ref() -> str:
    return f"dfconn_{secrets.token_hex(8)}"


class OrgApiConsentChallenge(models.Model):
    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENDING = "sending", "Sending"
        DELIVERED = "delivered", "Delivered"
        UNDELIVERED = "undelivered", "Undelivered"
        UNKNOWN_CONNECTION = "unknown_connection", "Unknown connection"
        OPTED_OUT = "opted_out", "Opted out"
        CONSUMED = "consumed", "Consumed"
        EXPIRED = "expired", "Expired"
        EXHAUSTED = "exhausted", "Exhausted"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(
        "org.OrgApiConnection",
        on_delete=models.CASCADE,
        related_name="consent_challenges",
    )
    organization = models.ForeignKey(
        "org.Organization", on_delete=models.CASCADE, related_name="+"
    )
    origin = models.CharField(max_length=300)
    capabilities = models.JSONField(default=list, blank=True)
    nonce_hash = models.CharField(max_length=64, blank=True, default="")
    outbound_auth = models.CharField(max_length=24, default="none")
    outbound_generation = models.PositiveBigIntegerField(default=1)
    key_version = models.PositiveBigIntegerField(default=1)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    state = models.CharField(max_length=24, choices=State.choices, default=State.QUEUED)
    is_renewal = models.BooleanField(default=False)
    registrable_domain = models.CharField(max_length=253, blank=True, default="")
    delivery_reason = models.CharField(max_length=32, blank=True, default="")
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["origin", "created_at"], name="org_consent_chal_origin"
            ),
            models.Index(
                fields=["registrable_domain", "created_at"],
                name="org_consent_chal_domain",
            ),
            models.Index(fields=["connection", "state"], name="org_consent_chal_state"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["connection"],
                condition=models.Q(state__in=OPEN_CHALLENGE_STATES),
                name="org_consent_one_open_challenge",
            ),
        ]


class OrgApiConsentOriginBudget(models.Model):
    key = models.CharField(max_length=300, unique=True)
    kind = models.CharField(max_length=8, choices=DESTINATION_KINDS)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    unanswered_by_org = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class OrgApiDestinationConsent(models.Model):
    class Source(models.TextChoices):
        DESTINATION = "destination", "Destination"
        OPERATOR_ATTESTED = "operator_attested", "Operator attested"

    connection = models.ForeignKey(
        "org.OrgApiConnection",
        on_delete=models.CASCADE,
        related_name="destination_consents",
    )
    capability = models.CharField(max_length=24, choices=CONSENT_CAPABILITIES)
    origin = models.CharField(max_length=300)
    outbound_auth = models.CharField(max_length=24, default="none")
    outbound_generation = models.PositiveBigIntegerField(default=1)
    key_version = models.PositiveBigIntegerField(default=1)
    token = models.ForeignKey(
        "org.OrgApiToken",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    token_prefix = models.CharField(max_length=16, blank=True, default="")
    challenge = models.ForeignKey(
        "org.OrgApiConsentChallenge",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    source = models.CharField(
        max_length=24, choices=Source.choices, default=Source.DESTINATION
    )
    attested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    attested_reason = models.TextField(blank=True, default="")
    granted_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=32, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "capability"],
                condition=models.Q(revoked_at__isnull=True),
                name="org_consent_one_live_capability",
            ),
            models.CheckConstraint(
                condition=models.Q(source="destination", token_prefix__gt="")
                | models.Q(source="operator_attested", attested_reason__gt=""),
                name="org_consent_source_provenance",
            ),
        ]


class OrgApiOriginSuppression(models.Model):
    class Reason(models.TextChoices):
        OPTED_OUT = "opted_out", "Opted out"
        UNANSWERED = "unanswered", "Unanswered"
        OPERATOR = "operator", "Operator"

    key = models.CharField(max_length=300)
    kind = models.CharField(max_length=8, choices=DESTINATION_KINDS)
    reason = models.CharField(max_length=16, choices=Reason.choices)
    org = models.ForeignKey(
        "org.Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "key", "org", "reason"],
                condition=models.Q(org__isnull=False),
                name="org_consent_suppress_org",
            ),
            models.UniqueConstraint(
                fields=["kind", "key", "reason"],
                condition=models.Q(org__isnull=True),
                name="org_consent_suppress_global",
            ),
        ]
