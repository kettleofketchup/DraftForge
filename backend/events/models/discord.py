from django.core.validators import MinValueValidator, RegexValidator
from django.db import models

from events.constants import StartMentionScope

discord_id_validator = RegexValidator(
    r"^(\d{17,20})?$",
    "Must be a valid Discord snowflake ID",
)


class DiscordEventConfigMixin(models.Model):
    """Abstract mixin for Discord integration configuration."""

    refusal_fix_channel_id = models.CharField(
        max_length=20,
        blank=True,
        default="",
        validators=[discord_id_validator],
    )
    refusal_fix_label = models.CharField(
        max_length=100,
        default="Ask an event host",
        validators=[RegexValidator(r"\S", "Must not be blank")],
    )
    refusal_fix_host_fallback = models.BooleanField(default=True)
    membership_discord_role_ids = models.JSONField(
        default=list,
        blank=True,
        help_text="Discord role IDs that count as membership (any one is enough)",
    )
    discord_create_event = models.BooleanField(
        default=False, help_text="Create a Discord scheduled event"
    )
    discord_sync_signups = models.BooleanField(
        default=False, help_text="Sync signups to the Discord event"
    )
    discord_event_title = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Custom title for Discord event (blank = use event name)",
    )
    discord_event_description = models.TextField(
        blank=True, default="", help_text="Custom description for Discord event"
    )
    discord_event_info = models.TextField(
        blank=True,
        default="",
        help_text="Additional info shown in the Discord event",
    )
    discord_signup_reminder = models.BooleanField(
        default=True,
        help_text="DM subscribers who haven't signed up before the event",
    )
    discord_signup_reminder_hours = models.IntegerField(
        default=24, help_text="Hours before event to send signup reminder"
    )
    discord_confirm_attendance = models.BooleanField(
        default=False,
        help_text=(
            "Post an attendance reminder in its channel (announcement channel when blank). "
            "Replies are not tracked; use the ready check to require confirmation."
        ),
    )
    discord_confirm_attendance_hours = models.IntegerField(
        default=2,
        help_text="Hours before event to post the attendance reminder",
    )
    discord_confirm_attendance_channel_id = models.CharField(
        max_length=20,
        blank=True,
        default="",
        validators=[discord_id_validator],
        help_text="Channel for the attendance reminder (blank = announcement channel)",
    )
    discord_profile_reminder = models.BooleanField(
        default=False,
        help_text="Remind users to complete their profile before the event",
    )
    discord_profile_reminder_hours = models.IntegerField(
        default=24,
        help_text="Hours before event to send profile update reminder",
    )
    discord_profile_reminder_channel_id = models.CharField(
        max_length=20,
        blank=True,
        default="",
        validators=[discord_id_validator],
        help_text="Channel for the profile reminder (blank = announcement channel)",
    )
    discord_new_event_channel_id = models.CharField(
        max_length=20,
        blank=True,
        default="",
        validators=[discord_id_validator],
        help_text="Channel for the new-event notice (blank = announcement channel)",
    )
    discord_mark_interested = models.BooleanField(
        default=False,
        help_text="Mark signups as 'interested' on the Discord scheduled event",
    )
    discord_post_signups = models.BooleanField(
        default=False,
        help_text="Post an event embed to a channel for reaction-based signups",
    )
    discord_post_signups_channel_id = models.CharField(
        max_length=20,
        blank=True,
        default="",
        validators=[discord_id_validator],
        help_text="Discord channel ID to post signup embed in",
    )
    discord_announcement = models.BooleanField(
        default=False,
        help_text="Post a pre-day announcement in a channel",
    )
    discord_announcement_channel_id = models.CharField(
        max_length=20,
        blank=True,
        default="",
        validators=[discord_id_validator],
        help_text="Discord channel ID for pre-day announcement",
    )
    discord_announcement_hours = models.IntegerField(
        default=24,
        help_text="Hours before event to post announcement",
    )
    discord_announcement_role_ids = models.JSONField(
        default=list,
        blank=True,
        help_text="List of Discord role IDs to @ mention in the announcement",
    )
    discord_signup_role_ids = models.JSONField(
        default=list,
        blank=True,
        help_text="List of Discord role IDs to @ mention in the signup post",
    )
    discord_start_mention = models.BooleanField(
        default=False,
        help_text="Mention signed-up members on the signup post before the event starts",
    )
    discord_start_mention_minutes = models.IntegerField(
        default=15,
        validators=[MinValueValidator(1)],
        help_text="Minutes before event to mention signed-up members",
    )
    discord_start_mention_scope = models.CharField(
        max_length=16,
        choices=StartMentionScope.choices,
        default=StartMentionScope.ALL_ACTIVE,
        help_text="Which signed-up members to mention",
    )
    discord_require_rank_screenshot = models.BooleanField(
        default=False,
        help_text="Require active ranked players to upload MMR screenshot",
    )
    discord_require_battlecup_screenshot = models.BooleanField(
        default=False,
        help_text="Require never-ranked players to upload battle cup ticket screenshot",
    )
    min_mmr = models.IntegerField(
        null=True,
        blank=True,
        help_text="Minimum MMR required for event approval (null = no minimum)",
    )
    event_voice_channel_id = models.CharField(
        max_length=20,
        blank=True,
        default="",
        validators=[discord_id_validator],
        help_text="Discord voice channel ID for the event call",
    )
    voice_presence_confirms = models.BooleanField(
        default=False,
        help_text="Joining the event voice channel confirms the ready check",
    )

    class Meta:
        abstract = True
