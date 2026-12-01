"""Ready checks, their entries and voice presence."""

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone as tz

from events.constants import VoicePresenceSource
from events.models.discord import discord_id_validator
from events.models.event import Event
from events.models.signups import EventSignup
from events.ready_check_constants import (
    ReadyCheckConfirmVia,
    ReadyCheckEntryState,
    ReadyCheckOutcome,
    ReadyCheckPhase,
)


class ReadyCheck(models.Model):
    event = models.ForeignKey(
        Event, on_delete=models.CASCADE, related_name="ready_checks"
    )
    phase = models.CharField(
        max_length=20,
        choices=ReadyCheckPhase.choices,
        default=ReadyCheckPhase.OPEN,
    )
    outcome = models.CharField(
        max_length=20, choices=ReadyCheckOutcome.choices, blank=True, default=""
    )
    settings_snapshot = models.JSONField(default=dict, blank=True)
    completion_pct = models.PositiveSmallIntegerField(null=True, blank=True)
    opened_at = models.DateTimeField(default=tz.now)
    escalated_at = models.DateTimeField(null=True, blank=True)
    chased_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    last_progress_at = models.DateTimeField(default=tz.now)
    opened_by = models.ForeignKey(
        "app.CustomUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    resolved_by = models.ForeignKey(
        "app.CustomUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    resolve_reason = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event"],
                condition=~models.Q(phase=ReadyCheckPhase.CANCELLED),
                name="events_readycheck_one_live_per_event",
            ),
        ]
        indexes = [
            models.Index(fields=["phase"], name="events_readycheck_phase_idx"),
        ]

    def __str__(self) -> str:
        return f"Ready check {self.pk} ({self.event_id}, {self.phase})"


class ReadyCheckEntry(models.Model):
    ready_check = models.ForeignKey(
        ReadyCheck, on_delete=models.CASCADE, related_name="entries"
    )
    signup = models.ForeignKey(
        EventSignup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ready_check_entries",
    )
    user = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.CASCADE,
        related_name="ready_check_entries",
    )
    state = models.CharField(
        max_length=20,
        choices=ReadyCheckEntryState.choices,
        default=ReadyCheckEntryState.PENDING,
    )
    confirmed_via = models.CharField(
        max_length=20, choices=ReadyCheckConfirmVia.choices, blank=True, default=""
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    nudged_at = models.DateTimeField(null=True, blank=True)
    dropped_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ready_check", "signup"],
                name="events_rcentry_unique_signup",
            ),
            models.UniqueConstraint(
                fields=["ready_check", "user"], name="events_rcentry_unique_user"
            ),
        ]
        indexes = [
            models.Index(
                fields=["ready_check", "state"], name="events_rcentry_state_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} in ready check {self.ready_check_id} ({self.state})"

    @classmethod
    def for_signup(
        cls, ready_check: ReadyCheck, signup: EventSignup
    ) -> "ReadyCheckEntry":
        return cls(ready_check=ready_check, signup=signup, user_id=signup.user_id)

    def clean(self) -> None:
        super().clean()
        if self.signup_id is None or self.ready_check_id is None:
            return
        if self.signup.user_id != self.user_id:
            raise ValidationError({"user": "Must match the signup's user."})
        if self.signup.event_id != self.ready_check.event_id:
            raise ValidationError({"signup": "Must belong to the ready check's event."})


class EventVoicePresence(models.Model):
    event = models.ForeignKey(
        Event, on_delete=models.CASCADE, related_name="voice_presences"
    )
    user = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.CASCADE,
        related_name="event_voice_presences",
    )
    guild_id = models.CharField(
        max_length=20, blank=True, default="", validators=[discord_id_validator]
    )
    channel_id = models.CharField(
        max_length=20, blank=True, default="", validators=[discord_id_validator]
    )
    present = models.BooleanField(default=False)
    source = models.CharField(
        max_length=16,
        choices=VoicePresenceSource.choices,
        default=VoicePresenceSource.FEED,
    )
    first_joined_at = models.DateTimeField(null=True, blank=True)
    last_joined_at = models.DateTimeField(null=True, blank=True)
    last_left_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "user"], name="events_voicepresence_unique"
            ),
        ]
        indexes = [
            models.Index(
                fields=["event", "present"], name="events_voicepres_present_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} voice presence for event {self.event_id}"
