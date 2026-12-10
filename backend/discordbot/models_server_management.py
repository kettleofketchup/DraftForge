from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from discordbot.server_management.constants import (
    DEFAULT_ADMIN_ALLOW,
    DEFAULT_STAFF_ALLOW,
    MANAGEABLE_OVERWRITE_MASK,
    SNOWFLAKE_RE,
)

LIVE_STATES = ("creating", "active")

validate_snowflake = RegexValidator(SNOWFLAKE_RE, "Enter a Discord snowflake id.")


def validate_overwrite_bits(value: str) -> None:
    if not value.isdigit() or int(value) & ~MANAGEABLE_OVERWRITE_MASK:
        raise ValidationError("Permission bits outside the manageable set.")


def _snowflake(**kwargs: object) -> models.CharField:
    return models.CharField(max_length=20, validators=[validate_snowflake], **kwargs)


class ManagedOrigin(models.TextChoices):
    CREATED = "created", "Created"
    ADOPTED = "adopted", "Adopted"


class DiscordServerManagement(models.Model):
    class State(models.TextChoices):
        DISABLED = "disabled", "Disabled"
        ENABLED = "enabled", "Enabled"
        REVOKING = "revoking", "Revoking"

    class SyncState(models.TextChoices):
        IDLE = "idle", "Idle"
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        OK = "ok", "OK"
        PARTIAL = "partial", "Partial"
        FAILED = "failed", "Failed"

    Origin = ManagedOrigin

    organization = models.OneToOneField(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="discord_management",
    )
    state = models.CharField(
        max_length=16, choices=State.choices, default=State.DISABLED
    )
    guild_id = _snowflake(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    admin_role_id = _snowflake(null=True, blank=True, unique=True)
    staff_role_id = _snowflake(null=True, blank=True, unique=True)
    admin_role_missing = models.BooleanField(default=False)
    staff_role_missing = models.BooleanField(default=False)
    admin_role_name = models.CharField(max_length=100, default="DF Admin")
    staff_role_name = models.CharField(max_length=100, default="DF Staff")
    admin_role_origin = models.CharField(
        max_length=16, choices=ManagedOrigin.choices, null=True, blank=True
    )
    staff_role_origin = models.CharField(
        max_length=16, choices=ManagedOrigin.choices, null=True, blank=True
    )
    admin_permissions = models.CharField(
        max_length=24,
        default=str(DEFAULT_ADMIN_ALLOW),
        validators=[validate_overwrite_bits],
    )
    staff_permissions = models.CharField(
        max_length=24,
        default=str(DEFAULT_STAFF_ALLOW),
        validators=[validate_overwrite_bits],
    )
    sync_state = models.CharField(
        max_length=16, choices=SyncState.choices, default=SyncState.IDLE
    )
    sync_requested_at = models.DateTimeField(null=True, blank=True)
    last_sync_started_at = models.DateTimeField(null=True, blank=True)
    last_sync_finished_at = models.DateTimeField(null=True, blank=True)
    last_sync_summary = models.JSONField(default=dict, blank=True)
    sync_generation = models.PositiveIntegerField(default=0)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Discord Server Management"
        verbose_name_plural = "Discord Server Management"
        constraints = [
            models.CheckConstraint(
                condition=Q(admin_role_id__isnull=True)
                | Q(staff_role_id__isnull=True)
                | ~Q(admin_role_id=models.F("staff_role_id")),
                name="dsm_distinct_role_slots",
            ),
        ]

    def role_binding_conflicts(self) -> bool:
        role_ids = {r for r in (self.admin_role_id, self.staff_role_id) if r}
        if not role_ids:
            return False
        if self.admin_role_id == self.staff_role_id:
            return True
        return (
            type(self)
            .objects.exclude(pk=self.pk)
            .filter(Q(admin_role_id__in=role_ids) | Q(staff_role_id__in=role_ids))
            .exists()
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        cross_slot = Q(pk__in=[])
        if self.admin_role_id:
            cross_slot |= Q(staff_role_id=self.admin_role_id)
        if self.staff_role_id:
            cross_slot |= Q(admin_role_id=self.staff_role_id)
        if (self.admin_role_id or self.staff_role_id) and (
            type(self).objects.exclude(pk=self.pk).filter(cross_slot).exists()
        ):
            raise ValidationError("Discord role is already bound to a management slot.")
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        if self.role_binding_conflicts():
            raise ValidationError("Discord role is already bound to a management slot.")

    def __str__(self) -> str:
        return f"Server management for org {self.organization_id} ({self.state})"

    def is_verified_fresh(self, org_server_id: str | None) -> bool:
        return bool(
            self.guild_id and self.verified_at and self.guild_id == org_server_id
        )

    def admin_allow(self) -> int:
        return int(self.admin_permissions)

    def staff_allow(self) -> int:
        return int(self.staff_permissions)


class DiscordManagedCategory(models.Model):
    class State(models.TextChoices):
        ACTIVE = "active", "Active"
        REMOVING = "removing", "Removing"
        MISSING = "missing", "Missing"

    Origin = ManagedOrigin

    management = models.ForeignKey(
        DiscordServerManagement, on_delete=models.CASCADE, related_name="categories"
    )
    guild_id = _snowflake()
    channel_id = _snowflake()
    state = models.CharField(max_length=16, choices=State.choices, default=State.ACTIVE)
    name = models.CharField(max_length=100, blank=True, default="")
    origin = models.CharField(max_length=16, choices=ManagedOrigin.choices)
    authorized_mask = models.CharField(
        max_length=24,
        default=str(MANAGEABLE_OVERWRITE_MASK),
        validators=[validate_overwrite_bits],
    )
    excluded_channel_ids = models.JSONField(default=list, blank=True)
    approved_private_channel_ids = models.JSONField(default=list, blank=True)
    lobby_channel_id = _snowflake(null=True, blank=True)
    last_applied_at = models.DateTimeField(null=True, blank=True)
    last_apply_error = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Discord Managed Category"
        verbose_name_plural = "Discord Managed Categories"
        constraints = [
            models.UniqueConstraint(
                fields=["management", "channel_id"],
                name="dsm_category_unique_per_management",
            ),
            models.UniqueConstraint(
                fields=["guild_id", "channel_id"],
                name="dsm_category_unique_per_guild",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name or self.channel_id} ({self.state})"


class DiscordManagedChannel(models.Model):
    class Kind(models.TextChoices):
        TEAM_VOICE = "team_voice", "Team voice"
        LOBBY_VOICE = "lobby_voice", "Lobby voice"

    class State(models.TextChoices):
        CREATING = "creating", "Creating"
        ACTIVE = "active", "Active"
        PENDING_DELETE = "pending_delete", "Pending delete"
        DELETED = "deleted", "Deleted"
        MISSING = "missing", "Missing"
        ABANDONED = "abandoned", "Abandoned"

    LIVE_STATES = LIVE_STATES

    management = models.ForeignKey(
        DiscordServerManagement,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="channels",
    )
    category = models.ForeignKey(
        DiscordManagedCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="channels",
    )
    guild_id = _snowflake()
    channel_id = _snowflake(null=True, blank=True)
    parent_id = _snowflake()
    kind = models.CharField(max_length=16, choices=Kind.choices)
    tournament = models.ForeignKey(
        "tournament.Tournament",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_discord_channels",
    )
    event = models.ForeignKey(
        "events.Event",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_discord_channels",
    )
    team = models.ForeignKey(
        "tournament.Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_discord_channels",
    )
    event_team = models.ForeignKey(
        "events.EventTeam",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_discord_channels",
    )
    name = models.CharField(max_length=100)
    user_limit = models.PositiveSmallIntegerField(default=0)
    state = models.CharField(
        max_length=16, choices=State.choices, default=State.CREATING
    )
    claimed_at = models.DateTimeField(null=True, blank=True)
    delete_after = models.DateTimeField(null=True, blank=True)
    delete_attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Discord Managed Channel"
        verbose_name_plural = "Discord Managed Channels"
        indexes = [
            models.Index(fields=["state", "delete_after"], name="dsm_channel_due_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(state__in=LIVE_STATES)
                | Q(tournament__isnull=False)
                | Q(event__isnull=False),
                name="dsm_channel_live_has_owner",
            ),
            models.CheckConstraint(
                condition=~Q(state__in=LIVE_STATES, kind="team_voice")
                | Q(team__isnull=False, event_team__isnull=True)
                | Q(team__isnull=True, event_team__isnull=False),
                name="dsm_channel_live_team_voice_one_team",
            ),
            models.UniqueConstraint(
                fields=["team"],
                condition=Q(state__in=LIVE_STATES),
                name="dsm_channel_one_live_per_team",
            ),
            models.UniqueConstraint(
                fields=["event_team"],
                condition=Q(state__in=LIVE_STATES),
                name="dsm_channel_one_live_per_event_team",
            ),
            models.UniqueConstraint(
                fields=["guild_id", "channel_id"],
                condition=Q(channel_id__isnull=False),
                name="dsm_channel_unique_per_guild",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind}, {self.state})"


class DiscordRoleRevocation(models.Model):
    class Reason(models.TextChoices):
        ORG_DELETED = "org_deleted", "Org deleted"
        RESET = "reset", "Reset"
        GUILD_SWITCH = "guild_switch", "Guild switch"
        ROLE_REPLACED = "role_replaced", "Role replaced"

    class State(models.TextChoices):
        PENDING = "pending", "Pending"
        DONE = "done", "Done"
        BOT_MISSING = "bot_missing", "Bot missing"
        BLOCKED = "blocked", "Blocked"

    Origin = ManagedOrigin

    org_id = models.PositiveIntegerField(null=True, blank=True)
    guild_id = _snowflake()
    role_id = _snowflake()
    origin = models.CharField(max_length=16, choices=ManagedOrigin.choices)
    category_ids = models.JSONField(default=list, blank=True)
    delete_role = models.BooleanField(default=False)
    reason = models.CharField(max_length=16, choices=Reason.choices)
    state = models.CharField(
        max_length=16, choices=State.choices, default=State.PENDING
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    retry_after = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Discord Role Revocation"
        verbose_name_plural = "Discord Role Revocations"
        indexes = [
            models.Index(
                fields=["state", "created_at"], name="dsm_revocation_state_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"Revoke role {self.role_id} in {self.guild_id} ({self.state})"
