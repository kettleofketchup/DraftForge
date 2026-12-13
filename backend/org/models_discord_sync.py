import uuid
from typing import TYPE_CHECKING

from django.db import models

if TYPE_CHECKING:
    from org.models import Organization

SUMMARY_KEYS: tuple[str, ...] = (
    "added",
    "reactivated",
    "deactivated",
    "protected",
    "unlinked_unchanged",
    "failed",
)


def default_summary() -> dict[str, int]:
    return dict.fromkeys(SUMMARY_KEYS, 0)


class MembershipSyncState(models.TextChoices):
    DISABLED = "disabled"
    PENDING = "pending"
    SYNCING = "syncing"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    BLOCKED = "blocked"


class MembershipSyncReason(models.TextChoices):
    BOT_UNAVAILABLE = "bot_unavailable"
    MEMBERS_INTENT_REQUIRED = "members_intent_required"
    MISSING_ACCESS = "missing_access"
    RATE_LIMITED = "rate_limited"
    FETCH_FAILED = "fetch_failed"
    INVALID_ROSTER = "invalid_roster"
    REPAIR_INCOMPLETE = "repair_incomplete"
    SOURCE_STALE = "source_stale"
    WORKER_STALE = "worker_stale"


class MembershipRunState(models.TextChoices):
    CLAIMED = "claimed"
    STAGING = "staging"
    READY = "ready"
    APPLYING = "applying"
    CHECKING = "checking"
    COMPLETED = "completed"
    FAILED = "failed"
    STALE = "stale"
    EXPIRED = "expired"


class MembershipCheckOrigin(models.TextChoices):
    HINT = "hint"
    GRANT = "grant"
    RUN = "run"


class MembershipCheckState(models.TextChoices):
    PENDING = "pending"
    CLAIMED = "claimed"
    DONE = "done"
    STALE = "stale"
    FAILED = "failed"


class OrgDiscordMembershipSync(models.Model):
    """Per-organization Discord membership sync configuration and health."""

    organization = models.OneToOneField(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="discord_membership_sync",
    )
    enabled = models.BooleanField(default=False)
    generation = models.PositiveBigIntegerField(default=0)
    guild_id = models.CharField(max_length=20, blank=True, default="")
    fence_revision = models.PositiveBigIntegerField(default=0)
    state = models.CharField(
        max_length=16,
        choices=MembershipSyncState.choices,
        default=MembershipSyncState.DISABLED,
    )
    reason = models.CharField(
        max_length=32, choices=MembershipSyncReason.choices, null=True, blank=True
    )
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    next_reconcile_at = models.DateTimeField(null=True, blank=True)
    last_summary = models.JSONField(default=default_summary, blank=True)
    current_run = models.ForeignKey(
        "org.OrgDiscordMembershipRun",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    last_manual_reconcile_at = models.DateTimeField(null=True, blank=True)
    failure_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "organization Discord membership sync"
        indexes = [
            models.Index(
                fields=["next_reconcile_at"],
                condition=models.Q(enabled=True),
                name="org_dsync_due_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"Discord membership sync for {self.organization_id} ({self.state})"

    @classmethod
    def for_org(cls, org: "Organization") -> "OrgDiscordMembershipSync":
        existing = cls.objects.filter(organization=org).first()
        return existing if existing is not None else cls(organization=org)


class OrgDiscordMembershipRun(models.Model):
    """One fenced roster reconciliation attempt."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="discord_membership_runs",
    )
    guild_id = models.CharField(max_length=20)
    generation = models.PositiveBigIntegerField()
    source_epoch = models.UUIDField()
    source_revision = models.PositiveBigIntegerField()
    state = models.CharField(
        max_length=16,
        choices=MembershipRunState.choices,
        default=MembershipRunState.CLAIMED,
    )
    lease_token_hash = models.CharField(max_length=64, blank=True, default="")
    lease_expires_at = models.DateTimeField()
    started_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    expected_pages = models.PositiveIntegerField(null=True, blank=True)
    raw_count = models.PositiveIntegerField(null=True, blank=True)
    human_count = models.PositiveIntegerField(null=True, blank=True)
    digest = models.CharField(max_length=64, blank=True, default="")
    phase_cursor = models.PositiveBigIntegerField(default=0)
    summary = models.JSONField(default=default_summary, blank=True)
    error_code = models.CharField(max_length=32, blank=True, default="")

    class Meta:
        indexes = [
            models.Index(
                fields=["organization", "-started_at"], name="org_dsync_run_org_idx"
            ),
            models.Index(
                fields=["state", "expires_at"], name="org_dsync_run_state_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"Membership run {self.id} ({self.state})"


class OrgDiscordMembershipRunPage(models.Model):
    """Staged, validated roster page for a run; deleted after cleanup."""

    run = models.ForeignKey(
        OrgDiscordMembershipRun, on_delete=models.CASCADE, related_name="pages"
    )
    page_index = models.PositiveIntegerField()
    members = models.JSONField(default=list)
    digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["run", "page_index"], name="uniq_org_dsync_run_page"
            ),
        ]

    def __str__(self) -> str:
        return f"Run {self.run_id} page {self.page_index}"


class OrgDiscordMembershipCheck(models.Model):
    """Durable queue entry for a fresh per-member Discord observation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="discord_membership_checks",
    )
    user = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    discord_id = models.CharField(max_length=20)
    origin = models.CharField(max_length=8, choices=MembershipCheckOrigin.choices)
    run = models.ForeignKey(
        OrgDiscordMembershipRun,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="checks",
    )
    generation = models.PositiveBigIntegerField()
    source_epoch = models.UUIDField(null=True, blank=True)
    baseline_revision = models.PositiveBigIntegerField(null=True, blank=True)
    token_hash = models.CharField(max_length=64, blank=True, default="")
    claimed_at = models.DateTimeField(null=True, blank=True)
    claimed_until = models.DateTimeField(null=True, blank=True)
    state = models.CharField(
        max_length=8,
        choices=MembershipCheckState.choices,
        default=MembershipCheckState.PENDING,
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "discord_id", "origin"],
                condition=models.Q(state="pending"),
                name="uniq_org_dsync_pending_check",
            ),
        ]
        indexes = [
            models.Index(
                fields=["state", "next_attempt_at"], name="org_dsync_check_due_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"Membership check {self.id} ({self.origin}, {self.state})"
