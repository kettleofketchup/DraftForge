from django.db import models
from django.utils import timezone

from seasons import types
from seasons.models.choices import ChannelState, NoticeStatus


class SeasonNotice(models.Model):
    """Outbox row: one fact a season may send a Discord message about."""

    season = models.ForeignKey(
        "seasons.Season", on_delete=models.CASCADE, related_name="notices"
    )
    message_key = models.CharField(max_length=types.NOTICE_MESSAGE_KEY_MAX)
    key = models.CharField(max_length=types.NOTICE_KEY_MAX, unique=True)
    facts = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16, choices=NoticeStatus.choices, default=NoticeStatus.PENDING
    )
    reason = models.CharField(
        max_length=types.NOTICE_REASON_MAX, blank=True, default=""
    )
    dm_done = models.BooleanField(default=False)
    channel_state = models.CharField(
        max_length=16, choices=ChannelState.choices, default=ChannelState.NONE
    )
    attempt_token = models.CharField(
        max_length=types.NOTICE_TOKEN_MAX, blank=True, default=""
    )
    lease_until = models.DateTimeField(null=True, blank=True)
    enqueued_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["status", "next_attempt_at"], name="seasons_notice_due_idx"
            ),
        ]

    def __str__(self) -> str:
        return self.key
