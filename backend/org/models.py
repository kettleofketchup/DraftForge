from collections.abc import Iterable
from typing import Any, Self

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from app.cache_utils import invalidate_after_commit, invalidate_obj
from common.game import GameType
from events.constants import PROOF_MAX_AGE_DAYS_DEFAULT
from org.log_actions import ORG_LOG_ACTION_CHOICES
from org.models_api_connections import (
    OrgApiConnection,  # noqa: F401
    OrgApiMmrDelivery,  # noqa: F401
    OrgApiMmrPullTarget,  # noqa: F401
    OrgApiPromotionAdoption,  # noqa: F401
    OrgApiPromotionBinding,  # noqa: F401
    OrgApiPromotionEventBinding,  # noqa: F401
    OrgApiRunCheckpoint,  # noqa: F401
    OrgApiSyncRun,  # noqa: F401
    OrgMmrRevisionCounter,  # noqa: F401
    OrgMmrSyncState,  # noqa: F401
)
from org.models_api_tokens import (
    OrgApiLimits,  # noqa: F401
    OrgApiToken,  # noqa: F401
    OrgApiTokenUsage,  # noqa: F401
)
from org.models_conduct import (
    AttendanceOutcome,  # noqa: F401
    OrgConductSettings,  # noqa: F401
)
from org.models_contributions import (
    ContributionEntry,  # noqa: F401
    ContributionPointValue,  # noqa: F401
)
from org.models_discord_sync import (
    OrgDiscordMembershipCheck,  # noqa: F401
    OrgDiscordMembershipRun,  # noqa: F401
    OrgDiscordMembershipRunPage,  # noqa: F401
    OrgDiscordMembershipSync,  # noqa: F401
)
from org.models_features import OrgFeature  # noqa: F401
from org.models_leadership import (
    CaptainReview,  # noqa: F401
    CaptainReviewDraft,  # noqa: F401
    CaptainTrait,  # noqa: F401
    CaptainTraitScore,  # noqa: F401
    EventCaptain,  # noqa: F401
    OrgLeadershipSettings,  # noqa: F401
)
from org.models_mmr_requests import MmrChangeRequest  # noqa: F401
from org.models_profiles import (
    PlayerDeadlockProfile,  # noqa: F401
    PlayerDotaProfile,  # noqa: F401
)
from org.models_promotion import (
    PromoSend,  # noqa: F401
    PromoTemplate,  # noqa: F401
)
from org.models_promotion_policy import PromotionCreditPolicy  # noqa: F401
from org.models_promotion_sync import (
    ExternalPromotionReceipt,  # noqa: F401
    PromotionContactOutbox,  # noqa: F401
)
from org.models_restrictions import MemberRsvpRestriction  # noqa: F401
from org.models_settings import OrgSettings  # noqa: F401
from org.models_theme import OrgTheme  # noqa: F401
from tournament.services.team_state_deletion import (
    TeamStateDeletionModel,
    TeamStateDeletionQuerySet,
)

GUILD_FIELD = "discord_server_id"


class OrganizationQuerySet(TeamStateDeletionQuerySet):
    def update(self, **kwargs: Any) -> int:
        if GUILD_FIELD not in kwargs:
            return super().update(**kwargs)
        with transaction.atomic(using=self.db):
            orgs = list(self.nocache().order_by("pk"))
            for org in orgs:
                for field, value in kwargs.items():
                    setattr(org, field, value)
                org.save(update_fields=list(kwargs))
            return len(orgs)


class Organization(TeamStateDeletionModel, models.Model):
    """Organization that owns leagues and tournaments."""

    name = models.CharField(max_length=255, db_index=True)
    description = models.TextField(blank=True, default="", max_length=10000)
    logo = models.URLField(blank=True, default="")
    discord_link = models.URLField(blank=True, default="")
    discord_server_id = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        help_text="Discord server (guild) ID for fetching members",
    )
    rules_template = models.TextField(blank=True, default="", max_length=50000)
    timezone = models.CharField(max_length=50, default="America/New_York")
    members_private = models.BooleanField(
        default=False,
        help_text="Restrict the member list to org staff (hides it from regular members)",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_organizations",
        null=True,
        blank=True,
    )
    admins = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="admin_organizations",
        blank=True,
    )
    staff = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="staff_organizations",
        blank=True,
    )
    promoters = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="promoter_organizations",
        blank=True,
    )
    default_league = models.ForeignKey(
        "league.League",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="default_for_organization",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "app_organization"
        base_manager_name = "objects"
        ordering = ["name"]
        verbose_name = "Organization"
        verbose_name_plural = "Organizations"
        indexes = [
            models.Index(fields=["created_at"]),
        ]

    objects = OrganizationQuerySet.as_manager()

    def __str__(self) -> str:
        return self.name

    def save(self, *args: Any, **kwargs: Any) -> None:
        fields = kwargs.get("update_fields")
        writes_guild = fields is None or GUILD_FIELD in fields
        saved = (
            None
            if self._state.adding or not writes_guild
            else type(self)
            .objects.nocache()
            .filter(pk=self.pk)
            .values_list(GUILD_FIELD)
            .first()
        )
        if saved is None:
            with transaction.atomic(savepoint=False):
                super().save(*args, **kwargs)
        elif (saved[0] or None) == (self.discord_server_id or None):
            names = fields or [
                f.name
                for f in self._meta.concrete_fields
                if not f.primary_key and f.name != GUILD_FIELD
            ]
            kwargs["update_fields"] = [n for n in names if n != GUILD_FIELD]
            with transaction.atomic(savepoint=False):
                super().save(*args, **kwargs)
        else:
            persist = import_string("org.discord_sync.config.persist_linked_guild")
            persist(self, save=lambda: super(Organization, self).save(*args, **kwargs))
        # cacheops' post_save handles invalidation.

    @transaction.atomic
    def delete(
        self, using: str | None = None, keep_parents: bool = False
    ) -> tuple[int, dict[str, int]]:
        list(
            self.members.select_for_update().order_by("pk").values_list("pk", flat=True)
        )
        for league in self.leagues.all():
            invalidate_obj(league)
        invalidate_after_commit(*self.tournaments.nocache())
        return super().delete(using=using, keep_parents=keep_parents)


class OrgUserQuerySet(TeamStateDeletionQuerySet):
    def delete(self) -> tuple[int, dict[str, int]]:
        with transaction.atomic(using=self.db):
            list(self.select_for_update().order_by("pk").values_list("pk", flat=True))
            return super().delete()

    def active(self) -> Self:
        return self.filter(is_active=True)


OrgUserManager = models.Manager.from_queryset(OrgUserQuerySet)


class OrgUser(TeamStateDeletionModel, models.Model):
    """User's membership and MMR within an organization."""

    user = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.CASCADE,
        related_name="org_memberships",
        db_index=True,
    )
    organization = models.ForeignKey(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="members",
        db_index=True,
    )
    guild_nickname = models.TextField(null=True, blank=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    # MMR verification
    has_active_dota_mmr = models.BooleanField(default=False)
    dota_mmr_last_verified = models.DateTimeField(null=True, blank=True)

    is_active = models.BooleanField(default=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivation_reason = models.CharField(
        max_length=32,
        blank=True,
        default="",
        choices=[("", "None"), ("discord_departure", "Discord departure")],
    )

    objects = OrgUserManager()
    _membership_user_id: int | None

    @classmethod
    def from_db(
        cls, db: str | None, field_names: Iterable[str], values: Iterable[Any]
    ) -> Self:
        instance = super().from_db(db, field_names, values)
        instance._membership_user_id = instance.__dict__.get("user_id")
        return instance

    def save(self, *args: Any, **kwargs: Any) -> None:
        adding = self._state.adding
        update_fields = kwargs.get("update_fields")
        writes_user = update_fields is None or bool(
            {"user", "user_id"}.intersection(update_fields)
        )
        changed = self.user_id != getattr(self, "_membership_user_id", None)
        if not adding and writes_user and (changed or update_fields is not None):
            # Resolve after org.models finishes loading.
            service = import_string(
                "org.api_connections.identity.member_identity_mutation"
            )
            with service(self):
                super().save(*args, **kwargs)
        else:
            if not adding and update_fields is None:
                deferred = self.get_deferred_fields()
                kwargs["update_fields"] = [
                    field.name
                    for field in self._meta.concrete_fields
                    if not field.primary_key
                    and field.name != "user"
                    and field.attname not in deferred
                ]
                writes_user = False
            super().save(*args, **kwargs)
        if adding or writes_user:
            self._membership_user_id = self.user_id

    def delete(
        self, using: str | None = None, keep_parents: bool = False
    ) -> tuple[int, dict[str, int]]:
        database = using or self._state.db or "default"
        with transaction.atomic(using=database):
            list(
                type(self)
                .objects.using(database)
                .select_for_update()
                .filter(pk=self.pk)
            )
            return super().delete(using=database, keep_parents=keep_parents)

    @property
    def needs_mmr_verification(self) -> bool:
        """Whether the MMR verification is older than the org's proof max age."""
        if not self.has_active_dota_mmr:
            return False
        if self.dota_mmr_last_verified is None:
            return True
        days_since = (timezone.now() - self.dota_mmr_last_verified).days
        return days_since > self.proof_max_age_days

    @property
    def proof_max_age_days(self) -> int:
        defaults = getattr(self.organization, "event_defaults", None)
        if defaults is None:
            return PROOF_MAX_AGE_DAYS_DEFAULT
        return defaults.proof_max_age_days

    class Meta:
        base_manager_name = "objects"
        unique_together = ["user", "organization"]
        indexes = [
            models.Index(
                fields=["organization", "is_active", "user"],
                name="org_orguser_active_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} @ {self.organization.name}"


class OrgLog(models.Model):
    """Audit log for organization admin team changes."""

    ACTION_CHOICES: list[tuple[str, str]] = ORG_LOG_ACTION_CHOICES

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="logs",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="org_actions_performed",
        help_text="User who performed the action",
    )
    action = models.CharField(max_length=50, choices=ACTION_CHOICES)
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="org_actions_received",
        help_text="User affected by the action (if applicable)",
    )
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "app_orglog"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "-created_at"]),
        ]
        verbose_name = "Organization Log"
        verbose_name_plural = "Organization Logs"

    def __str__(self) -> str:
        actor_name = self.actor.username if self.actor else "System"
        return f"{actor_name} {self.action} on {self.organization.name}"


class OrgUserGameMmr(models.Model):
    """Org-assigned MMR for one game; a missing row means 0."""

    org_user = models.ForeignKey(
        OrgUser, on_delete=models.CASCADE, related_name="game_mmrs"
    )
    game_type = models.PositiveSmallIntegerField()
    mmr = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        "app.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["org_user", "game_type"], name="org_user_game_mmr_unique"
            )
        ]

    def __str__(self) -> str:
        game = (
            GameType(self.game_type).label
            if self.game_type in GameType.values
            else str(self.game_type)
        )
        return f"{self.org_user_id} {game}: {self.mmr}"
