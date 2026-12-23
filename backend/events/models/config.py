"""Event configuration mixins, validators and org event defaults."""

from typing import TYPE_CHECKING

import nh3
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from common.game import GameType
from draft.models import TimeoutAction
from events.constants import (
    MAX_SIGNUP_LEAD_MINUTES,
    PROOF_MAX_AGE_DAYS_DEFAULT,
    PROOF_MAX_AGE_DAYS_MAX,
    MaybePlacement,
    MembershipRequirement,
    MultiRosterFit,
    PreCullPromotion,
    RestrictedMemberPolicy,
    SignupCloseMode,
    SignupOpenMode,
    StaffReasonPolicy,
)
from events.models.discord import DiscordEventConfigMixin
from events.ready_check_constants import (
    READY_CHECK_FIELD_RANGES,
    PostCullFillMode,
    ReadyCheckLowCompletionAction,
    ReadyCheckScope,
)
from lobby import passwords as lobby_passwords
from tournament.choices import (
    TOURNAMENT_TYPE_CHOICES,
    DotaLobbyLaunch,
    DotaLobbyMode,
    DraftStyles,
    GameMode,
)

if TYPE_CHECKING:
    from events.models.event import Event, EventRepeater


class RollCallMode(models.TextChoices):
    MANUAL = "manual", "Staff-verified"
    AUTOMATIC = "automatic", "Automatic"


def _range_validators(field: str) -> list[MinValueValidator | MaxValueValidator]:
    low, high = READY_CHECK_FIELD_RANGES[field]
    return [MinValueValidator(low), MaxValueValidator(high)]


class TournamentTemplateMixin(models.Model):
    """Abstract mixin for tournament creation blueprint fields."""

    tournament_name = models.CharField(max_length=255, blank=True, default="")
    tournament_league = models.ForeignKey(
        "league.League",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    tournament_type = models.CharField(
        max_length=30,
        choices=TOURNAMENT_TYPE_CHOICES,
        default="double_elimination",
    )
    game_type = models.IntegerField(choices=GameType.choices, default=GameType.DOTA2)
    draft_type = models.CharField(
        max_length=10,
        choices=[(s.value, s.value.title()) for s in DraftStyles],
        default=DraftStyles.shuffle.value,
    )
    people_per_team = models.IntegerField(default=5)
    number_of_teams = models.IntegerField(null=True, blank=True, default=2)
    tournament_date = models.DateTimeField(null=True, blank=True)
    game_mode = models.CharField(
        max_length=20, choices=GameMode.choices, default=GameMode.NORMAL
    )
    custom_game_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Custom game/lobby name (for custom game mode)",
    )
    captains_draft_time = models.IntegerField(
        default=10,
        help_text="Seconds per draft pick in Captain's Mode",
    )
    lobby_steam_league_id = models.IntegerField(
        null=True,
        blank=True,
        help_text="Steam league ID for Dota 2 lobby ticket",
    )
    auto_create_hero_drafts = models.BooleanField(default=False)
    draft_timer_enabled = models.BooleanField(default=True)
    draft_grace_time_ms = models.IntegerField(default=30000)
    draft_reserve_time_ms = models.IntegerField(default=30000)
    draft_timeout_action = models.CharField(
        max_length=32,
        choices=TimeoutAction.choices,
        default=TimeoutAction.SKIP_TURN,
    )
    hero_timer_enabled = models.BooleanField(default=True)
    hero_grace_time_ms = models.IntegerField(default=30000)
    hero_reserve_time_ms = models.IntegerField(default=90000)
    hero_draft_config = models.JSONField(null=True, blank=True, default=None)

    class Meta:
        abstract = True


class EventConfigMixin(models.Model):
    """Abstract mixin for event configuration fields."""

    timezone = models.CharField(max_length=50, default="America/New_York")
    min_players = models.IntegerField(null=True, blank=True)
    max_players = models.IntegerField(null=True, blank=True)
    # Hours before the start that self sign-ups close.
    signup_deadline_hours = models.IntegerField(
        null=True, blank=True, validators=[MinValueValidator(0)]
    )
    # Inert until #547.
    allow_team_signups = models.BooleanField(default=False)
    allow_user_signups = models.BooleanField(default=True)
    allow_on_behalf_signups = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Members may sign up another member; the member signed up must meet every rule",
    )
    ineligible_signup_handling = models.CharField(
        max_length=20,
        choices=[("pending_approval", "Pending approval"), ("refuse", "Refuse")],
        default="pending_approval",
    )
    restricted_member_policy = models.CharField(
        max_length=20,
        choices=RestrictedMemberPolicy.choices,
        default=RestrictedMemberPolicy.IGNORE,
        help_text="How a member's active RSVP restriction affects self sign-up",
    )
    membership_requirement = models.CharField(
        max_length=20,
        choices=MembershipRequirement.choices,
        default=MembershipRequirement.NONE,
        help_text="Who may sign themselves up; staff can still add anyone",
    )
    auto_approve = models.BooleanField(default=False)
    auto_confirm = models.BooleanField(default=False)
    require_mmr_verified = models.BooleanField(default=False)
    require_steam_id = models.BooleanField(default=False)
    require_profile_complete = models.BooleanField(default=False)
    require_steam_id_for_steam_games = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Require a registered Steam ID for Dota 2 and Deadlock events",
    )
    require_steam_id_when_skill_gated = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Require a registered Steam ID when the event gates on skill",
    )
    require_validated_proof = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Each gated skill metric needs current staff-validated proof",
    )
    proof_max_age_days = models.PositiveIntegerField(
        default=PROOF_MAX_AGE_DAYS_DEFAULT,
        db_default=PROOF_MAX_AGE_DAYS_DEFAULT,
        validators=[MinValueValidator(1), MaxValueValidator(PROOF_MAX_AGE_DAYS_MAX)],
        help_text="Days a staff validation of proof stays current",
    )
    roll_call_enabled = models.BooleanField(default=False)
    roll_call_mode = models.CharField(
        max_length=20,
        choices=RollCallMode.choices,
        default=RollCallMode.MANUAL,
    )
    ready_check_scope = models.CharField(
        max_length=20,
        choices=ReadyCheckScope.choices,
        default=ReadyCheckScope.MAIN_ONLY,
        help_text="Which signups the ready check asks to confirm",
    )
    ready_check_open_minutes = models.PositiveIntegerField(
        default=120,
        validators=_range_validators("ready_check_open_minutes"),
        help_text="Minutes before start that the ready check opens and DMs each asked member a Ready button",
    )
    ready_check_escalation_minutes = models.PositiveIntegerField(
        default=30,
        validators=_range_validators("ready_check_escalation_minutes"),
        help_text="Minutes before start to DM unconfirmed members a nudge (0 = off)",
    )
    ready_check_close_minutes = models.PositiveIntegerField(
        default=10,
        validators=_range_validators("ready_check_close_minutes"),
        help_text="Minutes before start that the ready check closes",
    )
    ready_check_chase_minutes = models.PositiveIntegerField(
        null=True,
        blank=True,
        default=30,
        validators=_range_validators("ready_check_chase_minutes"),
        help_text="Minutes before close to raise an ops notice for each unconfirmed member (blank = off)",
    )
    ready_check_min_completion_pct = models.PositiveSmallIntegerField(
        default=70,
        validators=_range_validators("ready_check_min_completion_pct"),
        help_text="Minimum percentage confirmed for the check to be binding",
    )
    ready_check_low_completion_action = models.CharField(
        max_length=20,
        choices=ReadyCheckLowCompletionAction.choices,
        default=ReadyCheckLowCompletionAction.NON_BINDING,
        help_text="What happens when completion is below the minimum",
    )
    ready_check_notify_on_signup = models.BooleanField(
        default=True,
        help_text="DM members on their first signup that confirmation is mandatory",
    )
    ready_check_drop_notice = models.BooleanField(
        default=True,
        help_text="DM members who are dropped by the ready check",
    )
    start_cull_enabled = models.BooleanField(
        default=False,
        help_text="Drop members who are not present shortly after start",
    )
    start_cull_minutes_after = models.PositiveIntegerField(
        default=1,
        validators=_range_validators("start_cull_minutes_after"),
        help_text="Minutes after start to run the start cull",
    )
    post_cull_fill_mode = models.CharField(
        max_length=20,
        choices=PostCullFillMode.choices,
        default=PostCullFillMode.LINE_ORDER,
        help_text="How freed seats are filled after drops",
    )
    line_withdraw_forfeits = models.BooleanField(
        default=True,
        db_default=True,
        help_text="A member who withdraws, declines or is rejected and signs up again goes to the back of the line.",
    )
    line_switch_restamps = models.BooleanField(
        default=True,
        db_default=True,
        help_text="Switching between Main and Maybe moves the signup to the back of the line.",
    )
    staff_reason_policy = models.CharField(
        max_length=20,
        choices=StaffReasonPolicy.choices,
        default=StaffReasonPolicy.OPTIONAL,
        db_default=StaffReasonPolicy.OPTIONAL,
        help_text="When staff must give a reason for a signup change.",
    )
    allow_spot_transfer = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Members may give their place in line to another eligible member; if the recipient already holds a place, the two swap.",
    )
    # Approval Requirements — which rank types are allowed
    allow_active_mmr = models.BooleanField(
        default=True,
        help_text="Allow players with active MMR to sign up",
    )
    allow_previous_rank = models.BooleanField(
        default=True,
        help_text="Allow players with previous (expired) rank to sign up",
    )
    allow_battlecup_rating = models.BooleanField(
        default=True,
        help_text="Allow never-ranked players (battle cup tier) to sign up",
    )
    signup_open_mode = models.CharField(
        max_length=16,
        choices=SignupOpenMode.choices,
        default=SignupOpenMode.MANUAL,
        help_text=(
            "How signups open. Manual: staff open them. Immediately: opens "
            "signups for every upcoming event already generated in the series "
            "horizon. Hours before start: opens signups_open_hours_before the "
            "event starts."
        ),
    )
    signups_open_hours_before = models.PositiveIntegerField(
        default=72,
        help_text="Hours before the start that signups open (scheduled mode)",
    )
    staff_signup_lead_minutes = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MaxValueValidator(MAX_SIGNUP_LEAD_MINUTES)],
        help_text="Minutes before the normal opening that staff may sign up (blank = no early window)",
    )
    contributor_signup_lead_minutes = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MaxValueValidator(MAX_SIGNUP_LEAD_MINUTES)],
        help_text="Minutes before the normal opening that contributors may sign up (blank = no early window)",
    )
    contributor_min_points = models.PositiveIntegerField(
        default=1,
        db_default=1,
        validators=[MinValueValidator(1)],
        help_text="All-time contribution points a member needs to count as a contributor",
    )
    signup_close_mode = models.CharField(
        max_length=16,
        choices=SignupCloseMode.choices,
        default=SignupCloseMode.ROLL_CALL,
        db_default=SignupCloseMode.ROLL_CALL,
        help_text="When self sign-ups close; later sign-ups join the waitlist",
    )
    # Null: one roster "main" with capacity max_players and no gates.
    roster_template = models.JSONField(null=True, blank=True, default=None)
    maybe_placement = models.CharField(
        max_length=16,
        choices=MaybePlacement.choices,
        default=MaybePlacement.SEPARATE,
        db_default=MaybePlacement.SEPARATE,
        help_text="Where Maybe RSVPs are listed",
    )
    multi_roster_fit = models.CharField(
        max_length=16,
        choices=MultiRosterFit.choices,
        default=MultiRosterFit.AWAITING_SORT,
        db_default=MultiRosterFit.AWAITING_SORT,
        help_text="Where a member who fits more than one roster goes",
    )
    pre_cull_promotion = models.CharField(
        max_length=20,
        choices=PreCullPromotion.choices,
        default=PreCullPromotion.LINE_ORDER,
        db_default=PreCullPromotion.LINE_ORDER,
        help_text="Who fills a freed main seat before the start cull",
    )
    allow_single_game_signups = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Members may sign up for a single game",
    )

    class Meta:
        abstract = True


class DiscordTournamentConfigMixin(models.Model):
    """Discord notification options for tournaments created from events."""

    discord_send_draft_link = models.BooleanField(
        default=True,
        help_text="DM participants the draft link when the team draft starts",
    )
    discord_send_herodraft_link = models.BooleanField(
        default=True,
        help_text="DM participants the hero draft link when a hero draft starts",
    )

    class Meta:
        abstract = True


class DotaLobbyConfigMixin(models.Model):
    """dota_lobby settings a series hands to its events and their tournaments.

    Same choices and defaults as the Tournament fields they are copied to.
    The password itself is a concrete field on EventRepeater and Event, not
    part of this mixin, so the auto-built copy lists never copy it blindly
    (events.lobby_password.series_lobby_password decides).
    """

    dota_lobby_mode = models.CharField(
        max_length=8, choices=DotaLobbyMode.choices, default=DotaLobbyMode.OFF
    )
    dota_lobby_launch = models.CharField(
        max_length=8, choices=DotaLobbyLaunch.choices, default=DotaLobbyLaunch.MANUAL
    )
    dota_lobby_region = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="dota_lobby region name; empty uses DOTA_LOBBY_REGION",
    )
    discord_send_lobby_info = models.BooleanField(
        default=False,
        help_text="DM rostered players the lobby name and password",
    )
    dota_lobby_password_mode = models.CharField(
        max_length=8,
        choices=lobby_passwords.PasswordMode.choices,
        default=lobby_passwords.PasswordMode.RANDOM,
        help_text="fixed: staff set the lobby password; random: generated per event",
    )

    class Meta:
        abstract = True


def normalize_event_fields(obj: "Event | EventRepeater") -> None:
    if obj.description:
        obj.description = nh3.clean(obj.description)


class OrgEventDefaults(
    TournamentTemplateMixin,
    EventConfigMixin,
    DiscordEventConfigMixin,
    DiscordTournamentConfigMixin,
):
    """Organization-level default configuration for new events and repeaters.

    All fields are optional with sensible defaults. When creating a new event
    or repeater, the frontend pre-fills the form from these defaults.
    """

    organization = models.OneToOneField(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="event_defaults",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Org event defaults"

    def __str__(self) -> str:
        return f"Event defaults for {self.organization.name}"
