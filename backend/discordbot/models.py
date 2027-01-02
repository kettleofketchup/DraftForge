from typing import NoReturn

from django.conf import settings
from django.db import models
from django.utils import timezone

from discordbot.models_server_management import (  # noqa: F401
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordRoleRevocation,
    DiscordServerManagement,
)


class EventTemplate(models.Model):
    """Reusable template for Discord events and announcements."""

    TEMPLATE_TYPE_CHOICES = [
        ("event", "Discord Event"),
        ("announcement", "Announcement"),
    ]

    name = models.CharField(max_length=100)
    template_type = models.CharField(max_length=20, choices=TEMPLATE_TYPE_CHOICES)
    title = models.CharField(max_length=256)
    description = models.TextField()
    color = models.CharField(max_length=7)  # Hex color
    channel_id = models.CharField(max_length=20)
    include_rsvp = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.name} ({self.template_type})"


class ScheduledEvent(models.Model):
    """Recurring or one-time scheduled event posts."""

    template = models.ForeignKey(
        EventTemplate,
        on_delete=models.CASCADE,
        related_name="scheduled_events",
    )

    # Scheduling
    is_recurring = models.BooleanField(default=False)
    day_of_week = models.IntegerField(null=True, blank=True)  # 0=Sunday, 6=Saturday
    time_of_day = models.TimeField(null=True, blank=True)
    next_post_at = models.DateTimeField()

    # Discord references (after posting)
    discord_event_id = models.CharField(max_length=20, null=True, blank=True)
    discord_message_id = models.CharField(max_length=20, null=True, blank=True)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.template.name} - next: {self.next_post_at}"


class RSVP(models.Model):
    """Tracks user RSVP responses via reactions."""

    STATUS_CHOICES = [
        ("yes", "Attending"),
        ("maybe", "Maybe"),
        ("no", "Not Attending"),
    ]

    scheduled_event = models.ForeignKey(
        ScheduledEvent,
        on_delete=models.CASCADE,
        related_name="rsvps",
    )
    discord_user_id = models.CharField(max_length=20)
    discord_username = models.CharField(max_length=100)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    responded_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ["scheduled_event", "discord_user_id"]

    def __str__(self) -> str:
        return f"{self.discord_username}: {self.status}"


class DiscordMessageLog(models.Model):
    """Audit log for all outbound Discord messages, with pre-send lease semantics.

    success states:
        NULL  → lease held; send in flight
        True  → message sent successfully
        False → send attempted and failed (transient or permanent)

    The partial unique index on (source, source_id) WHERE success IS NOT FALSE
    serializes claim attempts: only one worker can hold a NULL or True row for
    a given (source, source_id) at a time. Failed (False) rows are reclaimable
    so transient Discord errors don't permanently brick reminders. The
    sweep_stale_discord_leases beat task ages out NULL >5min and False >1hr.
    """

    # What was sent
    channel_id = models.CharField(max_length=64)
    embed_data = models.JSONField()

    # Discord response
    discord_message_id = models.CharField(max_length=64, null=True, blank=True)
    status_code = models.IntegerField(null=True, blank=True)
    response_data = models.JSONField(null=True, blank=True)
    success = models.BooleanField(null=True, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # Context — what triggered this message
    source = models.CharField(max_length=64, default="unknown")
    source_id = models.IntegerField(null=True, blank=True)

    # Groups pre-ledger DM sends under a tournament log; DMs now link via
    # DiscordDM.tournament_log.
    tournament_log = models.ForeignKey(
        "DiscordTournamentLog",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_logs",
    )

    # Manual fire tracking
    fired_by = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fired_discord_messages",
        help_text="User who manually fired this task (null = automatic)",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["source", "source_id"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "source_id"],
                condition=models.Q(success__isnull=True) | models.Q(success=True),
                name="uniq_discord_message_log_source_event_when_pending_or_success",
            ),
        ]

    def __str__(self) -> str:
        if self.success is None:
            state = "pending"
        elif self.success:
            state = "ok"
        else:
            state = "fail"
        return f"{self.source}:{self.source_id} → {self.channel_id} ({state})"


# ---------------------------------------------------------------------------
# Discord Event models
# ---------------------------------------------------------------------------


class ChannelType(models.TextChoices):
    TEXT = "text", "Text"
    FORUM = "forum", "Forum"
    ANNOUNCEMENT = "announcement", "Announcement"


class DMType(models.IntegerChoices):
    SIGNUP_REMINDER = 1, "Signup Reminder"


class DiscordEventMsgMixin(models.Model):
    """Abstract base for Discord messages tied to an event."""

    event = models.ForeignKey(
        "events.Event",
        on_delete=models.CASCADE,
        related_name="%(class)s_set",
    )
    channel_id = models.CharField(max_length=64)
    channel_type = models.CharField(
        max_length=20,
        choices=ChannelType.choices,
        default=ChannelType.TEXT,
    )
    message_id = models.CharField(max_length=64, null=True, blank=True)
    thread_id = models.CharField(max_length=64, null=True, blank=True)
    has_posted = models.BooleanField(default=False)
    message_last_updated = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class DiscordEventMsgSignup(DiscordEventMsgMixin):
    """The signup post for a Discord event."""

    class Meta:
        verbose_name = "Discord Event Signup Message"
        verbose_name_plural = "Discord Event Signup Messages"

    def __str__(self) -> str:
        return f"Signup msg for event {self.event_id} (posted={self.has_posted})"


class SignupDeliveryStatus(models.TextChoices):
    READY = "ready", "Ready"
    RESERVED = "reserved", "Reserved"
    SENDING = "sending", "Sending"
    DELIVERED = "delivered", "Delivered"
    EXHAUSTED = "exhausted", "Exhausted"
    UNCERTAIN = "uncertain", "Uncertain"


class SignupPostDeliveryState(models.Model):
    event = models.OneToOneField(
        "events.Event",
        on_delete=models.CASCADE,
        related_name="signup_delivery_state",
    )
    generation = models.PositiveIntegerField(default=0)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True)
    state = models.CharField(
        max_length=16,
        choices=SignupDeliveryStatus.choices,
        default=SignupDeliveryStatus.READY,
    )
    attempt_token = models.UUIDField(null=True)
    reserved_at = models.DateTimeField(null=True)
    active_log_id = models.IntegerField(null=True)
    receipt = models.JSONField(null=True)
    last_failure_category = models.CharField(max_length=32, null=True)
    last_failure_status = models.IntegerField(null=True)
    last_failure_code = models.IntegerField(null=True)
    updated_at = models.DateTimeField(auto_now=True)


class DiscordEventMsgAnnouncement(DiscordEventMsgMixin):
    """The announcement post for a Discord event."""

    class Meta:
        verbose_name = "Discord Event Announcement Message"
        verbose_name_plural = "Discord Event Announcement Messages"

    def __str__(self) -> str:
        return f"Announcement msg for event {self.event_id} (posted={self.has_posted})"


class DiscordEvent(models.Model):
    """Links a platform Event to its Discord guild presence."""

    event = models.OneToOneField(
        "events.Event",
        on_delete=models.CASCADE,
        related_name="discord_event",
    )
    guild_id = models.CharField(max_length=64)
    scheduled_event_id = models.CharField(max_length=64, null=True, blank=True)

    signup_message = models.OneToOneField(
        DiscordEventMsgSignup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="discord_event",
    )
    announcement = models.OneToOneField(
        DiscordEventMsgAnnouncement,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="discord_event",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Discord Event"
        verbose_name_plural = "Discord Events"

    def __str__(self) -> str:
        return f"DiscordEvent for event {self.event_id} (guild={self.guild_id})"


class DiscordEventDM(models.Model):
    """A direct message sent to a user about a Discord event."""

    discord_event = models.ForeignKey(
        DiscordEvent,
        on_delete=models.CASCADE,
        related_name="dms",
    )
    org_user = models.ForeignKey(
        "org.OrgUser",
        on_delete=models.CASCADE,
        related_name="discord_event_dms",
    )
    dm_type = models.IntegerField(choices=DMType.choices)
    message_id = models.CharField(max_length=64, null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    delivered = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    ledger_entry = models.OneToOneField(
        "discordbot.DiscordDM",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="event_dm",
    )

    class Meta:
        verbose_name = "Discord Event DM"
        verbose_name_plural = "Discord Event DMs"

    def __str__(self) -> str:
        return f"DM({self.get_dm_type_display()}) → {self.org_user_id}"

    @property
    def discord_user_id(self) -> str | None:
        """Return the Discord user ID from the linked CustomUser."""
        return self.org_user.user.discordId

    @property
    def can_send(self) -> bool:
        """Whether we can send a DM (user has a Discord ID)."""
        return bool(self.org_user.user.discordId)


class DiscordTournamentLog(models.Model):
    """Audit log for Discord notifications sent for tournaments.

    success state machine (matches DiscordMessageLog):
        NULL  → in flight (parent row created so child DMs can FK to it,
                send loop has not yet completed)
        True  → all DMs dispatched, recipient_count == number sent
        False → loop completed but no recipients reached (e.g., zero
                participants had a Discord ID, or every send failed)

    Consumers polling this table MUST treat success=NULL as "not done yet"
    and wait for a terminal True/False before reading recipient_count.
    See events.tournament_tasks.send_tournament_draft_links for the writer.
    """

    class NotificationType(models.TextChoices):
        DRAFT_LINK = "draft_link", "Draft Link"
        HERODRAFT_LINK = "herodraft_link", "Hero Draft Link"
        LOBBY_INFO = "lobby_info", "Lobby Info"

    class Category(models.TextChoices):
        NOTIFICATION = "notification", "Notification"
        SYSTEM = "system", "System"
        ERROR = "error", "Error"

    tournament = models.ForeignKey(
        "tournament.Tournament", on_delete=models.CASCADE, related_name="discord_logs"
    )
    category = models.CharField(
        max_length=20, choices=Category.choices, default=Category.NOTIFICATION
    )
    notification_type = models.CharField(
        max_length=20, choices=NotificationType.choices
    )
    message = models.TextField()
    recipient_count = models.IntegerField(default=0)
    success = models.BooleanField(null=True, blank=True, default=None)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Discord Tournament Log"
        verbose_name_plural = "Discord Tournament Logs"

    def __str__(self) -> str:
        if self.success is None:
            state = "pending"
        elif self.success:
            state = "ok"
        else:
            state = "fail"
        return f"{self.notification_type} for tournament {self.tournament_id} ({state})"


class LogCategory(models.IntegerChoices):
    SYSTEM = 1, "System"  # Bot-initiated: announcements, scheduled events
    INTERACTION = 2, "Interaction"  # User button clicks, selects
    SIGNUP = 3, "Signup"  # RSVP, approve, reject, confirm
    NOTIFICATION = 4, "Notification"  # Reminders, DMs


class DiscordEventLog(models.Model):
    """Audit log for Discord event API interactions."""

    discord_event = models.ForeignKey(
        DiscordEvent,
        on_delete=models.CASCADE,
        related_name="logs",
    )
    dm = models.ForeignKey(
        DiscordEventDM,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="logs",
    )
    message_log = models.ForeignKey(
        DiscordMessageLog,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="event_logs",
        help_text="Linked outbound message with embed data and Discord API response",
    )
    category = models.IntegerField(
        choices=LogCategory.choices,
        default=LogCategory.SYSTEM,
    )
    action = models.CharField(max_length=64)
    target_type = models.CharField(max_length=64, blank=True, default="")
    # Discord user who triggered the action (for interaction/signup logs)
    discord_user_id = models.CharField(max_length=64, blank=True, default="")
    discord_username = models.CharField(max_length=64, blank=True, default="")
    message_id = models.CharField(max_length=64, null=True, blank=True)
    status_code = models.IntegerField(null=True, blank=True)
    response_data = models.JSONField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")
    success = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Discord Event Log"
        verbose_name_plural = "Discord Event Logs"

    def __str__(self) -> str:
        return f"{self.action} ({'ok' if self.success else 'fail'}) for event {self.discord_event_id}"

    @classmethod
    def log_interaction(
        cls,
        event_id: int,
        action: str,
        discord_user_id: str | int = "",
        discord_username: str = "",
        success: bool = True,
        error_message: str = "",
    ) -> "DiscordEventLog | None":
        """Log a user interaction (button click, select, modal submit)."""
        try:
            discord_event = DiscordEvent.objects.get(event_id=event_id)
        except DiscordEvent.DoesNotExist:
            return None
        return cls.objects.create(
            discord_event=discord_event,
            category=LogCategory.INTERACTION,
            action=action,
            discord_user_id=str(discord_user_id),
            discord_username=str(discord_username),
            success=success,
            error_message=error_message,
        )

    @classmethod
    def log_signup(
        cls,
        event_id: int,
        action: str,
        discord_user_id: str | int = "",
        discord_username: str = "",
        success: bool = True,
        error_message: str = "",
    ) -> "DiscordEventLog | None":
        """Log a signup action (rsvp, approve, reject, confirm, etc.)."""
        try:
            discord_event = DiscordEvent.objects.get(event_id=event_id)
        except DiscordEvent.DoesNotExist:
            return None
        return cls.objects.create(
            discord_event=discord_event,
            category=LogCategory.SIGNUP,
            action=action,
            discord_user_id=str(discord_user_id),
            discord_username=str(discord_username),
            success=success,
            error_message=error_message,
        )


class DraftActivityChannel(models.Model):
    """Operator-managed voice channel binding; several channels may share a draft."""

    guild_id = models.CharField(max_length=20)
    channel_id = models.CharField(max_length=20, unique=True)
    draft = models.ForeignKey(
        "draft.HeroDraft", on_delete=models.CASCADE, null=True, blank=True
    )
    team_draft = models.ForeignKey(
        "draft.Draft", on_delete=models.CASCADE, null=True, blank=True
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(draft__isnull=False, team_draft__isnull=True)
                    | models.Q(draft__isnull=True, team_draft__isnull=False)
                ),
                name="draftactivitychannel_one_draft",
            )
        ]


class DraftActivityInstance(models.Model):
    """Keep an Activity attached to its original match when channels are reassigned."""

    instance_id = models.CharField(max_length=100, unique=True)
    guild_id = models.CharField(max_length=20)
    channel_id = models.CharField(max_length=20)
    draft = models.ForeignKey(
        "draft.HeroDraft", on_delete=models.CASCADE, null=True, blank=True
    )
    team_draft = models.ForeignKey(
        "draft.Draft", on_delete=models.CASCADE, null=True, blank=True
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(draft__isnull=False, team_draft__isnull=True)
                    | models.Q(draft__isnull=True, team_draft__isnull=False)
                ),
                name="draftactivityinstance_one_draft",
            )
        ]


class LedgerImmutableError(Exception):
    pass


class DMKind(models.TextChoices):
    SIGNUP_REMINDER = "signup_reminder"
    TOURNAMENT_DRAFT_LINK = "tournament_draft_link"
    TOURNAMENT_HERODRAFT_LINK = "tournament_herodraft_link"
    LOBBY_INFO = "lobby_info"
    SIGNUP_CONFIRMATION = "signup_confirmation"
    LEADERSHIP_REVIEW = "leadership_review"
    TEST_NOTIFICATION = "test_notification"
    PROFILE_REMINDER = "profile_reminder"
    FRIEND_ID_CHECK = "friend_id_check"
    POST_EVENT_SURVEY = "post_event_survey"
    SEASON_NOTICE = "season_notice"


class DMStatus(models.TextChoices):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    UNKNOWN = "unknown"
    SKIPPED_TEST_MODE = "skipped_test_mode"
    SKIPPED_NO_DISCORD = "skipped_no_discord"
    SKIPPED_DISABLED = "skipped_disabled"


class DMSubject(models.TextChoices):
    EVENT = "event"
    TOURNAMENT = "tournament"
    GAME_LOBBY = "game_lobby"
    CAPTAIN_SNAPSHOT = "captain_snapshot"
    SEASON = "season"


class DiscordDMQuerySet(models.QuerySet["DiscordDM"]):
    def delete(self) -> NoReturn:
        raise LedgerImmutableError("DiscordDM rows are never deleted")


DiscordDMManager = models.Manager.from_queryset(DiscordDMQuerySet)


class DiscordDM(models.Model):
    """Ledger row for one Discord DM the platform sent or decided not to send."""

    kind = models.CharField(max_length=32, choices=DMKind.choices)
    idempotency_key = models.CharField(max_length=200, unique=True)
    status = models.CharField(
        max_length=24, choices=DMStatus.choices, default=DMStatus.PENDING
    )
    attempts = models.PositiveSmallIntegerField(default=1)

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="discord_dms",
    )
    discord_user_id = models.CharField(max_length=32, blank=True)
    organization = models.ForeignKey(
        "org.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="discord_dms",
    )
    subject_type = models.CharField(
        max_length=32, choices=DMSubject.choices, blank=True
    )
    subject_id = models.BigIntegerField(null=True, blank=True)
    tournament_log = models.ForeignKey(
        DiscordTournamentLog,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dms",
    )
    context = models.JSONField(default=dict, blank=True)
    has_components = models.BooleanField(default=False)

    discord_channel_id = models.CharField(max_length=64, blank=True)
    discord_message_id = models.CharField(max_length=64, null=True, blank=True)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    error_code = models.IntegerField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)
    retryable = models.BooleanField(default=False)
    claim_token = models.CharField(max_length=64, blank=True)
    survey_invitation_id = models.UUIDField(null=True, blank=True)
    survey_purpose = models.CharField(max_length=16, blank=True)
    survey_fence = models.UUIDField(null=True, blank=True)

    created_at = models.DateTimeField(default=timezone.now)
    claimed_at = models.DateTimeField(default=timezone.now)
    send_started_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    first_clicked_at = models.DateTimeField(null=True, blank=True)
    last_clicked_at = models.DateTimeField(null=True, blank=True)
    click_count = models.PositiveIntegerField(default=0)
    backfilled_from = models.CharField(max_length=32, blank=True)

    objects = DiscordDMManager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Discord DM"
        verbose_name_plural = "Discord DMs"
        indexes = [
            models.Index(fields=["recipient", "-created_at"]),
            models.Index(fields=["organization", "kind", "-created_at"]),
            models.Index(fields=["subject_type", "subject_id"]),
            models.Index(fields=["status", "claimed_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["discord_message_id"],
                condition=models.Q(discord_message_id__isnull=False),
                name="uniq_discord_dm_message_id",
            ),
        ]

    @property
    def delivered_address(self) -> tuple[str, str] | None:
        if (
            self.status == DMStatus.SENT
            and self.discord_channel_id
            and self.discord_message_id
        ):
            return self.discord_channel_id, self.discord_message_id
        return None

    def __str__(self) -> str:
        return f"DM({self.kind}) {self.idempotency_key} ({self.status})"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise LedgerImmutableError("DiscordDM rows are never deleted")


class LiveMessageState(models.TextChoices):
    ACTIVE = "active"
    MISSING = "missing"
    BLOCKED = "blocked"
    SOURCE_GONE = "source_gone"
    EXPIRED = "expired"


class LiveDiscordMessage(models.Model):
    """A delivered message and the database revision its next edit must reflect."""

    renderer = models.CharField(max_length=64)
    subject_id = models.PositiveBigIntegerField()
    channel_id = models.CharField(max_length=20)
    message_id = models.CharField(max_length=20, unique=True)
    dm = models.OneToOneField(
        DiscordDM,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="live_message",
    )
    state = models.CharField(
        max_length=16, choices=LiveMessageState.choices, default=LiveMessageState.ACTIVE
    )
    revision = models.PositiveBigIntegerField(default=1)
    applied_revision = models.PositiveBigIntegerField(default=0)
    applied_hash = models.CharField(max_length=64, blank=True)
    next_attempt_at = models.DateTimeField(default=timezone.now, null=True, blank=True)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_revision = models.PositiveBigIntegerField(default=0)
    lease_hash = models.CharField(max_length=64, blank=True)
    failures = models.PositiveIntegerField(default=0)
    error_code = models.IntegerField(null=True, blank=True)
    last_edited_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["renderer", "subject_id"], name="discord_live_subject_idx"
            ),
            models.Index(
                fields=["expires_at", "id"],
                condition=models.Q(expires_at__isnull=False),
                name="discord_live_expiry_idx",
            ),
            models.Index(
                fields=["next_attempt_at", "id"],
                condition=models.Q(state="active", next_attempt_at__isnull=False),
                name="discord_live_due_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.renderer} {self.subject_id} ({self.message_id})"


class DiscordMembershipSource(models.Model):
    """Current bot producer and availability lease for one guild's member hints."""

    guild_id = models.CharField(max_length=20, unique=True)
    epoch = models.UUIDField(null=True, blank=True)
    owner_token_hash = models.CharField(max_length=64, blank=True, default="")
    owner_lease_expires_at = models.DateTimeField(null=True, blank=True)
    available = models.BooleanField(default=False)
    available_until = models.DateTimeField(null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True)
    observation_revision = models.PositiveBigIntegerField(default=0)
    producer_label = models.CharField(max_length=64, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Membership source {self.guild_id} (rev {self.observation_revision})"
