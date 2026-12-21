from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from notifications.registry import Channel

CHANNEL_CHOICES: list[tuple[str, str]] = [(c.value, c.value) for c in Channel]

# (fk field, ref field); the ref keeps the id after the target is deleted.
REF_FIELDS: tuple[tuple[str, str], ...] = (
    ("recipient", "recipient_ref"),
    ("organization", "organization_ref"),
    ("event", "event_ref"),
    ("tournament", "tournament_ref"),
)


class DeliveryStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SENT = "sent", "Sent"
    FAILED = "failed", "Failed"
    SUPPRESSED_OPT_OUT = "suppressed_opt_out", "Suppressed (opted out)"
    SKIPPED_NO_DISCORD = "skipped_no_discord", "Skipped (no Discord)"
    SKIPPED_TEST = "skipped_test", "Skipped (test mode)"
    EPHEMERAL_FALLBACK = "ephemeral_fallback", "Ephemeral fallback"
    EPHEMERAL_OPTED_OUT = "ephemeral_opted_out", "Ephemeral (opted out)"
    UNKNOWN = "unknown", "Unknown (send interrupted)"


def _ref_check(fk: str, ref: str) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(**{f"{fk}__isnull": True})
        | Q(**{f"{ref}__isnull": False, ref: F(f"{fk}_id")}),
        name=f"msgdelivery_{ref}_matches",
    )


class MessageDelivery(models.Model):
    """One planned member message and its outcome. Outlives its event/org."""

    message_key = models.CharField(max_length=64)
    group_key = models.CharField(max_length=64)
    essential = models.BooleanField(default=False)
    channel = models.CharField(max_length=16, choices=CHANNEL_CHOICES)
    status = models.CharField(
        max_length=24, choices=DeliveryStatus.choices, default=DeliveryStatus.PENDING
    )
    error_code = models.IntegerField(null=True, blank=True)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=200, unique=True, null=True, blank=True)
    payload = models.JSONField(default=dict, blank=True)

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_deliveries",
    )
    recipient_ref = models.PositiveBigIntegerField(null=True, blank=True)
    discord_user_id = models.CharField(max_length=32, blank=True, default="")
    organization = models.ForeignKey(
        "org.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_deliveries",
    )
    organization_ref = models.PositiveBigIntegerField(null=True, blank=True)
    event = models.ForeignKey(
        "events.Event",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_deliveries",
    )
    event_ref = models.PositiveBigIntegerField(null=True, blank=True)
    tournament = models.ForeignKey(
        "tournament.Tournament",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_deliveries",
    )
    tournament_ref = models.PositiveBigIntegerField(null=True, blank=True)
    dm = models.OneToOneField(
        "discordbot.DiscordDM",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_delivery",
    )

    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Message deliveries"
        ordering = ["-created_at", "-id"]
        constraints = [_ref_check(fk, ref) for fk, ref in REF_FIELDS]
        indexes = [
            models.Index(
                fields=["event_ref", "recipient_ref", "created_at"],
                name="msgdelivery_event_recip_idx",
            ),
            models.Index(
                fields=["organization_ref", "created_at"],
                name="msgdelivery_org_created_idx",
            ),
            models.Index(
                fields=["status", "created_at"], name="msgdelivery_status_idx"
            ),
            models.Index(fields=["created_at"], name="msgdelivery_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.message_key} -> {self.recipient_ref} ({self.status})"

    def fill_refs(self) -> None:
        for fk, ref in REF_FIELDS:
            fk_id = getattr(self, f"{fk}_id")
            if fk_id is not None:
                setattr(self, ref, fk_id)

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.fill_refs()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            touched = set(update_fields)
            kwargs["update_fields"] = touched | {
                ref for fk, ref in REF_FIELDS if fk in touched or f"{fk}_id" in touched
            }
        super().save(*args, **kwargs)
