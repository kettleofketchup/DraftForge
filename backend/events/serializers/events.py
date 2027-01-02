from datetime import datetime
from typing import Any

import nh3
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from pydantic import ValidationError as PydanticValidationError
from rest_framework import serializers

from app.permissions import request_user
from draft.catalogs.validation import ConfigurationError
from draft.services.configuration.registry import RegistrySubject, registry_for_subject
from draft.services.configuration.resolution import (
    OWNER_CONFIGURATION_FIELDS,
    current_owner_selection,
    normalize_selection,
    owner_configuration_status,
    owner_configuration_values,
    validate_owner_configuration,
)
from events.constants import MAX_SIGNUP_LEAD_MINUTES, EventState, SignupOpenMode
from events.membership_settings import validate_membership_settings
from events.models import (
    Event,
    EventRepeater,
    EventTeam,
    OrgEventDefaults,
    RepeaterSubscription,
)
from events.ready_check_settings import (
    READY_CHECK_FIELD_KWARGS,
    READY_CHECK_SETTINGS_FIELDS,
    validate_ready_check_settings,
)
from events.repeater import (
    DISCORD_CONFIG_FIELDS,
    DISCORD_TOURNAMENT_TEMPLATE_FIELDS,
    DOTA_LOBBY_CONFIG_FIELDS,
    EVENT_CONFIG_FIELDS,
    TOURNAMENT_TEMPLATE_FIELDS,
    validate_repeater_destinations,
)
from events.rosters.read import roster_payloads
from events.rosters.schemas import RosterTemplate, template_error_messages
from events.serializers.ready_check import EventStaffUserSerializer
from events.signup_schedule import (
    MAX_SIGNUPS_OPEN_HOURS_BEFORE,
    SIGNUP_OPEN_POLICY_FIELDS,
    apply_signup_open_policy,
    policy_from_explicit_open_at,
    reapply_signup_open_policy_if_changed,
    signup_policy_snapshot,
)
from events.tournament_sync import (
    same_selection,
    validate_tournament_sync,
)
from league.models import League
from league.permissions import check_lobby_steam_league_id
from lobby.passwords import MAX_LENGTH as LOBBY_PASSWORD_MAX_LENGTH
from lobby.passwords import PasswordMode, validate_password
from org.display_names import guild_nicknames, org_nicknames_public
from org.models import Organization
from org.permissions import can_view_org_members
from user.display_names import user_display_name

# The lobby password is write-only on every events serializer: event and
# series payloads are cached, public and handed to Celery. Staff and
# registered players read it from the lobby-password endpoints.
LOBBY_PASSWORD_FIELD_KWARGS = {
    "write_only": True,
    "required": False,
    "allow_blank": True,
    "max_length": LOBBY_PASSWORD_MAX_LENGTH,
    "trim_whitespace": False,
}


def _valid_fixed_password(value: str) -> str:
    try:
        return validate_password(value)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"dota_lobby_password": exc.messages})


DRAFT_TIME_KWARGS = {"min_value": 1}
GRACE_TIME_MS_KWARGS = {"min_value": 1000}
RESERVE_TIME_MS_KWARGS = {"min_value": 0}
TIMER_FIELD_KWARGS = {
    "draft_grace_time_ms": GRACE_TIME_MS_KWARGS,
    "draft_reserve_time_ms": RESERVE_TIME_MS_KWARGS,
    "hero_grace_time_ms": GRACE_TIME_MS_KWARGS,
    "hero_reserve_time_ms": RESERVE_TIME_MS_KWARGS,
}
SIGNUPS_OPEN_HOURS_KWARGS = {"max_value": MAX_SIGNUPS_OPEN_HOURS_BEFORE}
SIGNUP_WINDOW_FIELD_KWARGS: dict[str, dict[str, Any]] = {
    "staff_signup_lead_minutes": {"max_value": MAX_SIGNUP_LEAD_MINUTES},
    "contributor_signup_lead_minutes": {"max_value": MAX_SIGNUP_LEAD_MINUTES},
    "contributor_min_points": {"min_value": 1},
    "signup_deadline_hours": {
        "min_value": 0,
        "max_value": MAX_SIGNUPS_OPEN_HOURS_BEFORE,
    },
}


def validate_signup_window(data: dict[str, Any], current: object | None) -> None:
    """A scheduled open must come before the deadline close."""

    def value(name: str) -> Any:
        return data[name] if name in data else getattr(current, name, None)

    deadline = value("signup_deadline_hours")
    if value("signup_open_mode") != SignupOpenMode.SCHEDULED or deadline is None:
        return
    open_hours = value("signups_open_hours_before")
    if open_hours is not None and deadline >= open_hours:
        raise serializers.ValidationError(
            {
                "signup_deadline_hours": (
                    "Sign-ups would close before they open: they open "
                    f"{open_hours} hours before the start, so use fewer hours."
                )
            }
        )


def _configuration_error(exc: ConfigurationError) -> serializers.ValidationError:
    return serializers.ValidationError(
        {"hero_draft_config": [serializers.ErrorDetail(exc.detail, code=exc.code)]}
    )


def _subject(
    owner: Event | EventRepeater | OrgEventDefaults | None,
) -> RegistrySubject | None:
    if owner is None or owner.pk is None:
        return None
    kind = (
        "event"
        if isinstance(owner, Event)
        else "repeater"
        if isinstance(owner, EventRepeater)
        else "defaults"
    )
    return RegistrySubject(kind=kind, pk=owner.pk)


class HeroDraftOwnerMixin(serializers.Serializer):
    hero_draft_config_status = serializers.SerializerMethodField()

    def get_hero_draft_config_status(
        self, owner: Event | EventRepeater | OrgEventDefaults
    ) -> dict[str, Any]:
        return owner_configuration_status(
            game_type=owner.game_type,
            selection=owner.hero_draft_config,
            subject=_subject(owner),
            people_per_team=owner.people_per_team,
        ).model_dump(mode="json")

    def _configuration_owner(self) -> Event | EventRepeater | OrgEventDefaults | None:
        return self.instance

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        data = super().validate(data)
        owner = self._configuration_owner()
        subject = _subject(owner)
        if owner is None and data.get("event_repeater") is not None:
            subject = _subject(data["event_repeater"])
        elif owner is None:
            subject = self._apply_org_default_selection(data) or subject
        before = None if owner is None else owner_configuration_values(owner)
        defaults = {
            key: self.Meta.model._meta.get_field(key).get_default()
            for key in OWNER_CONFIGURATION_FIELDS
        }
        effective = {
            **(before or defaults),
            **{k: v for k, v in data.items() if k in defaults},
        }
        try:
            validate_owner_configuration(
                before=before,
                effective=effective,
                registry=registry_for_subject(subject),
                require_active_selection=True,
            )
            if isinstance(self.instance, EventRepeater):
                validate_repeater_destinations(owner, effective)
            if isinstance(self.instance, Event):
                validate_tournament_sync(
                    effective,
                    owner.tournament,
                    config_changed=not same_selection(
                        before["hero_draft_config"], effective["hero_draft_config"]
                    ),
                )
        except ConfigurationError as exc:
            raise _configuration_error(exc) from exc
        return data

    def _apply_org_default_selection(
        self, data: dict[str, Any]
    ) -> RegistrySubject | None:
        if "hero_draft_config" in data or data.get("organization") is None:
            return None
        defaults = (
            OrgEventDefaults.objects.nocache()
            .filter(organization=data["organization"])
            .first()
        )
        game_type = data.get(
            "game_type", self.Meta.model._meta.get_field("game_type").get_default()
        )
        if (
            defaults is None
            or defaults.hero_draft_config is None
            or int(defaults.game_type) != int(game_type)
        ):
            return None
        subject = _subject(defaults)
        data["hero_draft_config"] = current_owner_selection(
            game_type=game_type,
            selection=defaults.hero_draft_config,
            subject=subject,
        )
        return subject

    def validate_hero_draft_config(self, value: object | None) -> object | None:
        try:
            return normalize_selection(value)
        except ConfigurationError as exc:
            raise serializers.ValidationError(exc.detail, code=exc.code) from exc


ROSTER_CONFIG_FIELDS = [
    "roster_template",
    "maybe_placement",
    "multi_roster_fit",
    "pre_cull_promotion",
    "allow_single_game_signups",
]


class RosterTemplateFieldMixin(serializers.Serializer):
    def validate_roster_template(self, value: object | None) -> dict[str, Any] | None:
        if value is None:
            return None
        try:
            template = RosterTemplate.model_validate(value)
        except PydanticValidationError as exc:
            raise serializers.ValidationError(template_error_messages(exc)) from exc
        return template.model_dump(mode="json")


class _CancellationReasonField(serializers.CharField):
    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class CancelEventSerializer(serializers.Serializer):
    reason = _CancellationReasonField(
        required=False,
        default="",
        allow_blank=True,
        max_length=2000,
        trim_whitespace=False,
    )


class LobbySteamLeagueMixin:
    """Gate a changed lobby_steam_league_id; ``source`` holds the current or
    inherited values (instance, or the series for a one-off)."""

    def check_lobby_steam_league(
        self, data: dict, source: Event | EventRepeater | OrgEventDefaults | None
    ) -> None:
        if "lobby_steam_league_id" not in data:
            return
        value = data["lobby_steam_league_id"]
        if source is not None and value == source.lobby_steam_league_id:
            return
        check_lobby_steam_league_id(
            request_user(self.context),
            value,
            data.get("tournament_league", getattr(source, "tournament_league", None)),
        )


class TournamentLeagueOrgMixin:
    """Reject a tournament_league owned by another organization.

    Resolves the org from the instance on update, else from the incoming body.
    Neither available (create with an org the view supplies later) — skip.
    """

    def validate_tournament_league(self, value: League | None) -> League | None:
        if value is None:
            return value
        org_id = (
            self.instance.organization_id
            if self.instance is not None
            else self.initial_data.get("organization")
        )
        if org_id is not None and value.organization_id != org_id:
            raise serializers.ValidationError(
                "League must belong to the event's organization."
            )
        return value


class EventRepeaterSlimSerializer(serializers.ModelSerializer):
    """Lightweight serializer for repeater list views (events page Series tab)."""

    organization_name = serializers.CharField(
        source="organization.name", read_only=True
    )
    subscriber_count = serializers.IntegerField(read_only=True, default=0)
    is_subscribed = serializers.BooleanField(read_only=True, default=False)
    next_event_date = serializers.DateTimeField(read_only=True, default=None)

    class Meta:
        model = EventRepeater
        fields = [
            "id",
            "organization",
            "organization_name",
            "name",
            "frequency",
            "day_of_week",
            "time_of_day",
            "timezone",
            "is_active",
            "discord_notify_new_events",
            "subscriber_count",
            "is_subscribed",
            "next_event_date",
        ]


class EventRepeaterSerializer(
    RosterTemplateFieldMixin,
    HeroDraftOwnerMixin,
    LobbySteamLeagueMixin,
    TournamentLeagueOrgMixin,
    serializers.ModelSerializer,
):
    organization_name = serializers.CharField(
        source="organization.name", read_only=True
    )
    subscriber_count = serializers.IntegerField(read_only=True, default=0)
    is_subscribed = serializers.BooleanField(read_only=True, default=False)
    next_event_date = serializers.DateTimeField(read_only=True, default=None)

    class Meta:
        model = EventRepeater
        fields = [
            "id",
            "organization",
            "organization_name",
            "name",
            "description",
            "frequency",
            "day_of_week",
            "time_of_day",
            "starts_at",
            "ends_at",
            "generate_days_ahead",
            "is_active",
            "created_by",
            "created_at",
            "updated_at",
            # TournamentTemplate
            "tournament_name",
            "tournament_league",
            "tournament_type",
            "game_type",
            "draft_type",
            "people_per_team",
            "number_of_teams",
            "tournament_date",
            "game_mode",
            "custom_game_name",
            "captains_draft_time",
            "lobby_steam_league_id",
            "draft_timer_enabled",
            "draft_grace_time_ms",
            "draft_reserve_time_ms",
            "draft_timeout_action",
            "hero_timer_enabled",
            "hero_grace_time_ms",
            "hero_reserve_time_ms",
            # EventConfig
            "timezone",
            "min_players",
            "max_players",
            "signup_deadline_hours",
            "allow_team_signups",
            "allow_user_signups",
            "allow_on_behalf_signups",
            "auto_approve",
            "auto_confirm",
            "require_mmr_verified",
            "require_steam_id",
            "require_profile_complete",
            "require_steam_id_for_steam_games",
            "require_steam_id_when_skill_gated",
            "require_validated_proof",
            "proof_max_age_days",
            "roll_call_enabled",
            "roll_call_mode",
            "allow_active_mmr",
            "allow_previous_rank",
            "allow_battlecup_rating",
            "signup_open_mode",
            "signups_open_hours_before",
            "staff_signup_lead_minutes",
            "contributor_signup_lead_minutes",
            "contributor_min_points",
            "signup_close_mode",
            "ready_check_scope",
            "ready_check_open_minutes",
            "ready_check_escalation_minutes",
            "ready_check_close_minutes",
            "ready_check_chase_minutes",
            "ready_check_min_completion_pct",
            "ready_check_low_completion_action",
            "ready_check_notify_on_signup",
            "ready_check_drop_notice",
            "start_cull_enabled",
            "start_cull_minutes_after",
            "post_cull_fill_mode",
            "line_withdraw_forfeits",
            "line_switch_restamps",
            "staff_reason_policy",
            "ineligible_signup_handling",
            "restricted_member_policy",
            "refusal_fix_channel_id",
            "refusal_fix_label",
            "refusal_fix_host_fallback",
            "membership_requirement",
            "membership_discord_role_ids",
            "allow_spot_transfer",
            *ROSTER_CONFIG_FIELDS,
            # DiscordConfig
            "discord_create_event",
            "discord_sync_signups",
            "discord_event_title",
            "discord_event_description",
            "discord_event_info",
            "discord_signup_reminder",
            "discord_signup_reminder_hours",
            "discord_confirm_attendance",
            "discord_confirm_attendance_hours",
            "discord_profile_reminder",
            "discord_profile_reminder_hours",
            "discord_confirm_attendance_channel_id",
            "discord_profile_reminder_channel_id",
            "discord_new_event_channel_id",
            "discord_mark_interested",
            "discord_post_signups",
            "discord_post_signups_channel_id",
            "discord_announcement",
            "discord_announcement_channel_id",
            "discord_announcement_hours",
            "discord_announcement_role_ids",
            "discord_signup_role_ids",
            "discord_start_mention",
            "discord_start_mention_minutes",
            "discord_start_mention_scope",
            "discord_require_rank_screenshot",
            "discord_require_battlecup_screenshot",
            "min_mmr",
            "event_voice_channel_id",
            "voice_presence_confirms",
            "discord_notify_new_events",
            # DiscordTournamentConfig
            "auto_create_hero_drafts",
            "hero_draft_config",
            "hero_draft_config_status",
            "discord_send_draft_link",
            "discord_send_herodraft_link",
            # DotaLobbyConfig
            "dota_lobby_mode",
            "dota_lobby_launch",
            "dota_lobby_region",
            "discord_send_lobby_info",
            "dota_lobby_password_mode",
            "dota_lobby_password",
            "subscriber_count",
            "is_subscribed",
            "next_event_date",
        ]
        read_only_fields = [
            "id",
            "created_by",
            "created_at",
            "updated_at",
            "subscriber_count",
            "is_subscribed",
            "next_event_date",
        ]
        extra_kwargs = {
            "dota_lobby_password": LOBBY_PASSWORD_FIELD_KWARGS,
            "captains_draft_time": DRAFT_TIME_KWARGS,
            **TIMER_FIELD_KWARGS,
            "signups_open_hours_before": SIGNUPS_OPEN_HOURS_KWARGS,
            **SIGNUP_WINDOW_FIELD_KWARGS,
            **READY_CHECK_FIELD_KWARGS,
        }

    def validate_description(self, value: str | None) -> str | None:
        return nh3.clean(value) if value else value

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        data = super().validate(data)
        game_type = data.get(
            "game_type", self.instance.game_type if self.instance else 1
        )
        game_mode = data.get(
            "game_mode", self.instance.game_mode if self.instance else "normal"
        )
        if game_type != 1 and game_mode in ("captains_mode", "turbo"):
            raise serializers.ValidationError(
                {"game_mode": f"{game_mode} is only available for Dota 2."}
            )
        self.check_lobby_steam_league(data, self.instance)
        validate_ready_check_settings(
            data, self.instance, is_create=self.instance is None
        )
        validate_signup_window(data, self.instance)
        validate_membership_settings(data, self.instance)
        # Fixed: the series stores the password. Random: it stores none,
        # each event generates its own.
        mode = data.get(
            "dota_lobby_password_mode",
            (
                self.instance.dota_lobby_password_mode
                if self.instance
                else PasswordMode.RANDOM
            ),
        )
        if mode == PasswordMode.FIXED:
            current = self.instance.dota_lobby_password if self.instance else ""
            data["dota_lobby_password"] = _valid_fixed_password(
                data.get("dota_lobby_password", current)
            )
        else:
            data["dota_lobby_password"] = ""
        return data


class EventSlimSerializer(serializers.ModelSerializer):
    """Lightweight serializer for event list views — only fields needed for cards."""

    organization_name = serializers.CharField(
        source="organization.name", read_only=True
    )
    signup_count = serializers.IntegerField(read_only=True, default=0)
    confirmed_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Event
        fields = [
            "id",
            "organization",
            "organization_name",
            "name",
            "scheduled_at",
            "ends_at",
            "state",
            "game_type",
            "tournament_name",
            "tournament_league",
            "tournament_type",
            "draft_type",
            "people_per_team",
            "number_of_teams",
            "signup_count",
            "confirmed_count",
            "event_repeater",
            "is_off_schedule",
            # Reminder fields needed by fire_due_reminders — see
            # events/scheduling/registry.py REMINDERS list. Test
            # tests/test_serializers.py::EventSlimSerializerReminderFieldsTest
            # asserts these stay in sync with the registry.
            "discord_announcement",
            "discord_announcement_hours",
            "discord_announcement_channel_id",
            "discord_signup_reminder",
            "discord_signup_reminder_hours",
            "discord_confirm_attendance",
            "discord_confirm_attendance_hours",
            "discord_profile_reminder",
            "discord_profile_reminder_hours",
            "discord_start_mention",
            "discord_start_mention_minutes",
            *READY_CHECK_SETTINGS_FIELDS,
        ]
        read_only_fields = ["ends_at", *READY_CHECK_SETTINGS_FIELDS]


class ManagedEventSerializer(serializers.ModelSerializer):
    """Row of GET /api/events/managed/; the flags are set by events.managed."""

    organization_name = serializers.CharField(
        source="organization.name", read_only=True
    )
    signup_count = serializers.IntegerField(read_only=True)
    confirmed_count = serializers.IntegerField(read_only=True)
    pending_count = serializers.IntegerField(read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)
    user_can_edit = serializers.BooleanField(read_only=True)
    user_can_manage_event_staff = serializers.BooleanField(read_only=True)
    completion_awards_points = serializers.BooleanField(read_only=True)

    class Meta:
        model = Event
        fields = [
            "id",
            "organization",
            "organization_name",
            "name",
            "state",
            "scheduled_at",
            "ends_at",
            "signups_open_at",
            "tournament",
            "signup_count",
            "confirmed_count",
            "pending_count",
            "is_overdue",
            "user_can_edit",
            "user_can_manage_event_staff",
            "completion_awards_points",
        ]
        read_only_fields = fields


class EventSerializer(
    RosterTemplateFieldMixin,
    HeroDraftOwnerMixin,
    LobbySteamLeagueMixin,
    TournamentLeagueOrgMixin,
    serializers.ModelSerializer,
):
    organization_name = serializers.CharField(
        source="organization.name", read_only=True
    )
    event_repeater_name = serializers.CharField(
        source="event_repeater.name", read_only=True, default=None
    )
    # Use annotated fields from queryset (no per-row queries)
    signup_count = serializers.IntegerField(read_only=True, default=0)
    confirmed_count = serializers.IntegerField(read_only=True, default=0)
    # Per-request override; populated in the view layer AFTER the cached payload
    # is resolved, so the cache stays user-agnostic.
    user_can_manage = serializers.BooleanField(read_only=True, default=False)
    user_can_manage_event_staff = serializers.BooleanField(
        read_only=True, default=False
    )
    manage_viewer_pk = serializers.IntegerField(
        read_only=True, allow_null=True, default=None
    )
    user_is_event_operator = serializers.BooleanField(read_only=True, default=False)
    host = EventStaffUserSerializer(read_only=True)
    helpers = EventStaffUserSerializer(many=True, read_only=True)
    steam_id_required = serializers.BooleanField(read_only=True)
    rosters = serializers.SerializerMethodField()

    def get_rosters(self, instance: Event) -> list[dict[str, Any]]:
        return roster_payloads(instance)

    def to_representation(self, instance: Event) -> dict[str, Any]:
        nicks: dict[int, str | None] = {}
        org_id = instance.organization_id
        if org_nicknames_public(org_id):
            staff_ids = [user.pk for user in instance.helpers.all()]
            if instance.host_id is not None:
                staff_ids.append(instance.host_id)
            nicks = guild_nicknames(org_id, staff_ids)
        self.context["_staff_guild_nicknames"] = nicks
        return super().to_representation(instance)

    class Meta:
        model = Event
        fields = [
            "id",
            "organization",
            "organization_name",
            "event_repeater",
            "event_repeater_name",
            "name",
            "description",
            "scheduled_at",
            "ends_at",
            "signups_open_at",
            "state",
            "host",
            "helpers",
            "contributions_awarded_at",
            "conduct_finalized_at",
            "tournament",
            "created_by",
            "created_at",
            "updated_at",
            "signup_count",
            "confirmed_count",
            # TournamentTemplate
            "tournament_name",
            "tournament_league",
            "tournament_type",
            "game_type",
            "draft_type",
            "people_per_team",
            "number_of_teams",
            "tournament_date",
            "game_mode",
            "custom_game_name",
            "captains_draft_time",
            "lobby_steam_league_id",
            "draft_timer_enabled",
            "draft_grace_time_ms",
            "draft_reserve_time_ms",
            "draft_timeout_action",
            "hero_timer_enabled",
            "hero_grace_time_ms",
            "hero_reserve_time_ms",
            # EventConfig
            "timezone",
            "min_players",
            "max_players",
            "signup_deadline_hours",
            "allow_team_signups",
            "allow_user_signups",
            "allow_on_behalf_signups",
            "auto_approve",
            "auto_confirm",
            "require_mmr_verified",
            "require_steam_id",
            "require_profile_complete",
            "require_steam_id_for_steam_games",
            "require_steam_id_when_skill_gated",
            "require_validated_proof",
            "proof_max_age_days",
            "roll_call_enabled",
            "roll_call_mode",
            "allow_active_mmr",
            "allow_previous_rank",
            "allow_battlecup_rating",
            "signup_open_mode",
            "signups_open_hours_before",
            "staff_signup_lead_minutes",
            "contributor_signup_lead_minutes",
            "contributor_min_points",
            "signup_close_mode",
            "ready_check_scope",
            "ready_check_open_minutes",
            "ready_check_escalation_minutes",
            "ready_check_close_minutes",
            "ready_check_chase_minutes",
            "ready_check_min_completion_pct",
            "ready_check_low_completion_action",
            "ready_check_notify_on_signup",
            "ready_check_drop_notice",
            "start_cull_enabled",
            "start_cull_minutes_after",
            "post_cull_fill_mode",
            "line_withdraw_forfeits",
            "line_switch_restamps",
            "staff_reason_policy",
            "ineligible_signup_handling",
            "restricted_member_policy",
            "refusal_fix_channel_id",
            "refusal_fix_label",
            "refusal_fix_host_fallback",
            "membership_requirement",
            "membership_discord_role_ids",
            "allow_spot_transfer",
            *ROSTER_CONFIG_FIELDS,
            # DiscordConfig
            "discord_create_event",
            "discord_sync_signups",
            "discord_event_title",
            "discord_event_description",
            "discord_event_info",
            "discord_signup_reminder",
            "discord_signup_reminder_hours",
            "discord_confirm_attendance",
            "discord_confirm_attendance_hours",
            "discord_profile_reminder",
            "discord_profile_reminder_hours",
            "discord_confirm_attendance_channel_id",
            "discord_profile_reminder_channel_id",
            "discord_new_event_channel_id",
            "discord_mark_interested",
            "discord_post_signups",
            "discord_post_signups_channel_id",
            "discord_announcement",
            "discord_announcement_channel_id",
            "discord_announcement_hours",
            "discord_announcement_role_ids",
            "discord_signup_role_ids",
            "discord_start_mention",
            "discord_start_mention_minutes",
            "discord_start_mention_scope",
            "discord_require_rank_screenshot",
            "discord_require_battlecup_screenshot",
            "min_mmr",
            "event_voice_channel_id",
            "voice_presence_confirms",
            # DiscordTournamentConfig
            "auto_create_hero_drafts",
            "hero_draft_config",
            "hero_draft_config_status",
            "discord_send_draft_link",
            "discord_send_herodraft_link",
            # DotaLobbyConfig
            "dota_lobby_mode",
            "dota_lobby_launch",
            "dota_lobby_region",
            "discord_send_lobby_info",
            "dota_lobby_password_mode",
            "dota_lobby_password",
            "user_can_manage",
            "user_can_manage_event_staff",
            "manage_viewer_pk",
            "user_is_event_operator",
            "is_off_schedule",
            "steam_id_required",
            "rosters",
        ]
        read_only_fields = [
            "id",
            "state",
            "contributions_awarded_at",
            "conduct_finalized_at",
            "event_repeater",
            "is_off_schedule",
            "tournament",
            "created_by",
            "created_at",
            "updated_at",
        ]
        extra_kwargs = {
            "dota_lobby_password": LOBBY_PASSWORD_FIELD_KWARGS,
            "captains_draft_time": DRAFT_TIME_KWARGS,
            **TIMER_FIELD_KWARGS,
            "signups_open_hours_before": SIGNUPS_OPEN_HOURS_KWARGS,
            **SIGNUP_WINDOW_FIELD_KWARGS,
            **READY_CHECK_FIELD_KWARGS,
        }

    def create(self, validated_data: dict[str, Any]) -> Event:
        if self._takes_legacy_open_at(validated_data):
            validated_data.update(
                policy_from_explicit_open_at(
                    validated_data["scheduled_at"], validated_data["signups_open_at"]
                )
            )
            return super().create(validated_data)
        defaults = OrgEventDefaults.objects.filter(
            organization=validated_data["organization"]
        ).first()
        if defaults is not None:
            for field in SIGNUP_OPEN_POLICY_FIELDS:
                validated_data.setdefault(field, getattr(defaults, field))
        probe = Event(
            scheduled_at=validated_data["scheduled_at"],
            **{
                f: validated_data[f]
                for f in SIGNUP_OPEN_POLICY_FIELDS
                if f in validated_data
            },
        )
        apply_signup_open_policy(probe, timezone.now())
        validated_data["signups_open_at"] = probe.signups_open_at
        return super().create(validated_data)

    def update(self, instance: Event, validated_data: dict[str, Any]) -> Event:
        before = signup_policy_snapshot(instance)
        upcoming = instance.state == EventState.UPCOMING
        legacy = upcoming and self._takes_legacy_open_at(validated_data)
        if legacy:
            validated_data.update(
                policy_from_explicit_open_at(
                    validated_data.get("scheduled_at", instance.scheduled_at),
                    validated_data["signups_open_at"],
                )
            )
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        update_fields = [*validated_data, "updated_at"]
        if (
            upcoming
            and not legacy
            and reapply_signup_open_policy_if_changed(instance, before, timezone.now())
            and "signups_open_at" not in update_fields
        ):
            update_fields.append("signups_open_at")
        instance.save(update_fields=update_fields)
        return instance

    @staticmethod
    def _takes_legacy_open_at(validated_data: dict[str, Any]) -> bool:
        return (
            "signups_open_at" in validated_data
            and "signup_open_mode" not in validated_data
        )

    def validate_description(self, value: str | None) -> str | None:
        return nh3.clean(value) if value else value

    def validate_organization(self, value: Organization) -> Organization:
        if self.instance is not None and value.pk != self.instance.organization_id:
            raise serializers.ValidationError(
                "An event cannot move to another organization."
            )
        return value

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        data = super().validate(data)
        game_type = data.get(
            "game_type", self.instance.game_type if self.instance else 1
        )
        game_mode = data.get(
            "game_mode", self.instance.game_mode if self.instance else "normal"
        )
        if game_type != 1 and game_mode in ("captains_mode", "turbo"):
            raise serializers.ValidationError(
                {"game_mode": f"{game_mode} is only available for Dota 2."}
            )
        self.check_lobby_steam_league(data, self.instance)
        validate_ready_check_settings(
            data, self.instance, is_create=self.instance is None
        )
        validate_signup_window(data, self.instance)
        validate_membership_settings(data, self.instance)

        # Single events have no subscriber list — discord_signup_reminder DMs
        # subscribed users, which is a series-level concept on EventRepeater.
        # Reject signup_reminder=True on events without a repeater. Only run
        # this check when the request actually touches one of those fields
        # (or on create) — otherwise pre-existing invalid state would block
        # every unrelated PATCH on the event, even one that just changes the
        # name.
        is_create = self.instance is None
        touches_relevant_fields = (
            "discord_signup_reminder" in data or "event_repeater" in data
        )
        if is_create or touches_relevant_fields:
            repeater = data.get(
                "event_repeater",
                self.instance.event_repeater if self.instance else None,
            )
            # On create an absent field is validated as False, but the model
            # default (True) is what gets saved, so a single event can still end
            # up with reminder=True. An explicit True on a single event is rejected.
            default_reminder = (
                self.instance.discord_signup_reminder if self.instance else False
            )
            signup_reminder = data.get("discord_signup_reminder", default_reminder)
            if repeater is None and signup_reminder:
                raise serializers.ValidationError(
                    {
                        "discord_signup_reminder": (
                            "Signup reminder DMs require a recurring event series — "
                            "single events have no subscribers."
                        )
                    }
                )
        self._validate_ends_at(data)
        self._validate_lobby_password(data)
        return data

    def _validate_ends_at(self, data: dict[str, Any]) -> None:
        if "ends_at" not in data and "scheduled_at" not in data:
            return
        instance = self.instance
        ends_at = data.get("ends_at", instance.ends_at if instance else None)
        if ends_at is None:
            return
        scheduled_at = data.get(
            "scheduled_at", instance.scheduled_at if instance else None
        )
        if scheduled_at is not None and ends_at <= scheduled_at:
            raise serializers.ValidationError(
                {"ends_at": "End time must be after the start time."}
            )

    def _validate_lobby_password(self, data: dict[str, Any]) -> None:
        """Fixed needs a valid password; random keeps or generates one.

        Switching to random (or a random event without a password) leaves the
        password empty, so Event.save generates one. A random event keeps its
        password otherwise; regenerating is a separate staff action.
        """
        instance = self.instance
        previous_mode = instance.dota_lobby_password_mode if instance else None
        mode = data.get(
            "dota_lobby_password_mode", previous_mode or PasswordMode.RANDOM
        )
        if mode == PasswordMode.FIXED:
            current = (
                instance.dota_lobby_password
                if instance and previous_mode == PasswordMode.FIXED
                else ""
            )
            data["dota_lobby_password"] = _valid_fixed_password(
                data.get("dota_lobby_password", current)
            )
        elif (
            instance is not None
            and previous_mode == PasswordMode.RANDOM
            and instance.dota_lobby_password
        ):
            data.pop("dota_lobby_password", None)
        else:
            data["dota_lobby_password"] = ""


class EventTeamSerializer(serializers.ModelSerializer):
    captain_name = serializers.SerializerMethodField()
    # Annotated from queryset
    member_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = EventTeam
        fields = [
            "id",
            "event",
            "name",
            "captain",
            "captain_name",
            "member_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def _viewer_sees_org_members(self, org_id: int) -> bool:
        memo: dict[int, bool] = self.context.setdefault("_team_org_visible", {})
        if org_id not in memo:
            request = self.context.get("request")
            memo[org_id] = request is not None and can_view_org_members(
                request.user, org_id
            )
        return memo[org_id]

    def _captain_nicknames(self, obj: EventTeam) -> dict[int, str | None]:
        org_id = obj.event.organization_id
        memo: dict[int, dict[int, str | None]] = self.context.setdefault(
            "_team_captain_nicknames", {}
        )
        nicks = memo.setdefault(org_id, {})
        if obj.captain_id not in nicks:
            parent = self.parent
            rows = (
                list(parent.instance)
                if isinstance(parent, serializers.ListSerializer) and parent.instance
                else [obj]
            )
            ids = {
                row.captain_id for row in rows if row.event.organization_id == org_id
            } | {obj.captain_id}
            ids -= nicks.keys()
            found = guild_nicknames(org_id, ids)
            nicks.update({user_id: found.get(user_id) for user_id in ids})
        return nicks

    def get_captain_name(self, obj: EventTeam) -> str:
        nick = None
        if self._viewer_sees_org_members(obj.event.organization_id):
            nick = self._captain_nicknames(obj).get(obj.captain_id)
        return user_display_name(obj.captain, guild_nickname=nick)

    def validate_event(self, value: Event) -> Event:
        if self.instance is not None and value.pk != self.instance.event_id:
            raise serializers.ValidationError("Event cannot be changed.")
        return value


class OrgEventDefaultsSerializer(
    RosterTemplateFieldMixin,
    HeroDraftOwnerMixin,
    LobbySteamLeagueMixin,
    TournamentLeagueOrgMixin,
    serializers.ModelSerializer,
):
    class Meta:
        model = OrgEventDefaults
        fields = [
            "id",
            "organization",
            # TournamentTemplateMixin
            "tournament_name",
            "tournament_league",
            "tournament_type",
            "game_type",
            "draft_type",
            "people_per_team",
            "number_of_teams",
            "game_mode",
            "custom_game_name",
            "captains_draft_time",
            "lobby_steam_league_id",
            "draft_timer_enabled",
            "draft_grace_time_ms",
            "draft_reserve_time_ms",
            "draft_timeout_action",
            "hero_timer_enabled",
            "hero_grace_time_ms",
            "hero_reserve_time_ms",
            # EventConfigMixin
            "timezone",
            "min_players",
            "max_players",
            "signup_deadline_hours",
            "allow_team_signups",
            "allow_user_signups",
            "allow_on_behalf_signups",
            "auto_approve",
            "auto_confirm",
            "require_mmr_verified",
            "require_steam_id",
            "require_profile_complete",
            "require_steam_id_for_steam_games",
            "require_steam_id_when_skill_gated",
            "require_validated_proof",
            "proof_max_age_days",
            "roll_call_enabled",
            "roll_call_mode",
            "allow_active_mmr",
            "allow_previous_rank",
            "allow_battlecup_rating",
            "signup_open_mode",
            "signups_open_hours_before",
            "staff_signup_lead_minutes",
            "contributor_signup_lead_minutes",
            "contributor_min_points",
            "signup_close_mode",
            "ready_check_scope",
            "ready_check_open_minutes",
            "ready_check_escalation_minutes",
            "ready_check_close_minutes",
            "ready_check_chase_minutes",
            "ready_check_min_completion_pct",
            "ready_check_low_completion_action",
            "ready_check_notify_on_signup",
            "ready_check_drop_notice",
            "start_cull_enabled",
            "start_cull_minutes_after",
            "post_cull_fill_mode",
            "line_withdraw_forfeits",
            "line_switch_restamps",
            "staff_reason_policy",
            "ineligible_signup_handling",
            "restricted_member_policy",
            "refusal_fix_channel_id",
            "refusal_fix_label",
            "refusal_fix_host_fallback",
            "membership_requirement",
            "membership_discord_role_ids",
            "allow_spot_transfer",
            *ROSTER_CONFIG_FIELDS,
            # DiscordEventConfigMixin
            "discord_create_event",
            "discord_sync_signups",
            "discord_event_title",
            "discord_event_description",
            "discord_event_info",
            "discord_signup_reminder",
            "discord_signup_reminder_hours",
            "discord_confirm_attendance",
            "discord_confirm_attendance_hours",
            "discord_profile_reminder",
            "discord_profile_reminder_hours",
            "discord_confirm_attendance_channel_id",
            "discord_profile_reminder_channel_id",
            "discord_new_event_channel_id",
            "discord_mark_interested",
            "discord_post_signups",
            "discord_post_signups_channel_id",
            "discord_announcement",
            "discord_announcement_channel_id",
            "discord_announcement_hours",
            "discord_announcement_role_ids",
            "discord_signup_role_ids",
            "discord_start_mention",
            "discord_start_mention_minutes",
            "discord_start_mention_scope",
            "discord_require_rank_screenshot",
            "discord_require_battlecup_screenshot",
            "min_mmr",
            "event_voice_channel_id",
            "voice_presence_confirms",
            # DiscordTournamentConfig
            "auto_create_hero_drafts",
            "hero_draft_config",
            "hero_draft_config_status",
            "discord_send_draft_link",
            "discord_send_herodraft_link",
        ]
        read_only_fields = ["id", "organization"]
        extra_kwargs = {
            "captains_draft_time": DRAFT_TIME_KWARGS,
            **TIMER_FIELD_KWARGS,
            "signups_open_hours_before": SIGNUPS_OPEN_HOURS_KWARGS,
            **SIGNUP_WINDOW_FIELD_KWARGS,
            **READY_CHECK_FIELD_KWARGS,
        }

    def validate(self, data: dict) -> dict:
        data = super().validate(data)
        self.check_lobby_steam_league(data, self.instance)
        validate_ready_check_settings(
            data, self.instance, is_create=self.instance is None
        )
        validate_signup_window(data, self.instance)
        validate_membership_settings(data, self.instance)
        return data


class RepeaterSubscriptionSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    nickname = serializers.CharField(source="user.nickname", read_only=True)
    discordNickname = serializers.CharField(
        source="user.discordNickname", read_only=True
    )
    discordId = serializers.CharField(source="user.discordId", read_only=True)
    avatar = serializers.CharField(source="user.avatar", read_only=True)

    class Meta:
        model = RepeaterSubscription
        fields = [
            "id",
            "username",
            "nickname",
            "discordNickname",
            "discordId",
            "avatar",
            "created_at",
        ]


ONE_OFF_OVERRIDE_FIELDS = (
    ["name", "description"]
    + TOURNAMENT_TEMPLATE_FIELDS
    + EVENT_CONFIG_FIELDS
    + DISCORD_CONFIG_FIELDS
    + DISCORD_TOURNAMENT_TEMPLATE_FIELDS
    + DOTA_LOBBY_CONFIG_FIELDS
    + ["dota_lobby_password"]
)


class OneOffEventCreateSerializer(
    RosterTemplateFieldMixin,
    HeroDraftOwnerMixin,
    LobbySteamLeagueMixin,
    serializers.ModelSerializer,
):
    """Validates the body of POST /events/repeaters/<pk>/create-event/.

    Every config key is optional: an absent key means "inherit from the series",
    so nothing here may carry a `default` — that would clobber the inherited value.
    Never call .save() on this serializer; the view calls create_off_schedule_event.
    """

    def _configuration_owner(self) -> EventRepeater:
        return self.context["repeater"]

    OVERRIDE_FIELDS = ONE_OFF_OVERRIDE_FIELDS

    scheduled_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField(required=False, allow_null=True)
    open_signups = serializers.BooleanField(required=False, default=False)

    class Meta:
        model = Event
        fields = ONE_OFF_OVERRIDE_FIELDS + [
            "scheduled_at",
            "ends_at",
            "open_signups",
            "hero_draft_config_status",
        ]
        extra_kwargs = {
            **{name: {"required": False} for name in ONE_OFF_OVERRIDE_FIELDS},
            "dota_lobby_password": LOBBY_PASSWORD_FIELD_KWARGS,
            "captains_draft_time": {"required": False, **DRAFT_TIME_KWARGS},
            **{
                name: {"required": False, **kwargs}
                for name, kwargs in TIMER_FIELD_KWARGS.items()
            },
            "signups_open_hours_before": {
                "required": False,
                **SIGNUPS_OPEN_HOURS_KWARGS,
            },
            **{
                name: {"required": False, **kwargs}
                for name, kwargs in SIGNUP_WINDOW_FIELD_KWARGS.items()
            },
            **{
                name: {"required": False, **kwargs}
                for name, kwargs in READY_CHECK_FIELD_KWARGS.items()
            },
        }

    def validate_scheduled_at(self, value: datetime) -> datetime:
        if value <= timezone.now():
            raise serializers.ValidationError("Scheduled time must be in the future.")
        repeater = self.context["repeater"]
        if repeater.ends_at and value.date() > repeater.ends_at:
            raise serializers.ValidationError(
                "Scheduled time is after this series' end date."
            )
        return value

    def validate_tournament_league(self, value: League | None) -> League | None:
        repeater = self.context["repeater"]
        if value is not None and value.organization_id != repeater.organization_id:
            raise serializers.ValidationError(
                "League must belong to the series' organization."
            )
        return value

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        data = super().validate(data)
        repeater = self.context["repeater"]
        validate_signup_window(data, repeater)
        # Same cross-field rule EventSerializer.validate and
        # EventRepeaterSerializer.validate carry; "effective" = override else series.
        game_type = data.get("game_type", repeater.game_type)
        game_mode = data.get("game_mode", repeater.game_mode)
        if game_mode in ("captains_mode", "turbo") and game_type != 1:
            raise serializers.ValidationError(
                {"game_mode": f"'{game_mode}' is only valid for Dota 2 events."}
            )
        ends_at = data.get("ends_at")
        if ends_at is not None and ends_at <= data["scheduled_at"]:
            raise serializers.ValidationError(
                {"ends_at": "End time must be after the start time."}
            )
        self.check_lobby_steam_league(data, repeater)
        validate_ready_check_settings(data, repeater, is_create=False)
        validate_membership_settings(data, repeater)
        # The effective mode decides: fixed needs a password (typed here or
        # the series' fixed one); random generates one, so any typed
        # password is dropped.
        overrides = data.get("overrides", {})
        mode = data.get("dota_lobby_password_mode", repeater.dota_lobby_password_mode)
        if mode == PasswordMode.FIXED:
            inherited = (
                repeater.dota_lobby_password
                if repeater.dota_lobby_password_mode == PasswordMode.FIXED
                else ""
            )
            password = _valid_fixed_password(data.get("dota_lobby_password", inherited))
            data["dota_lobby_password"] = password
            overrides["dota_lobby_password"] = password
        else:
            data.pop("dota_lobby_password", None)
            overrides.pop("dota_lobby_password", None)
        return data

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        validated = super().to_internal_value(data)
        # Source overrides from the COERCED values, never the raw body:
        # tournament_league is a ForeignKey and setattr() rejects a bare pk.
        validated["overrides"] = {
            k: validated[k]
            for k in self.OVERRIDE_FIELDS
            if k in data and k in validated
        }
        if validated.get("ends_at") is not None:
            validated["overrides"]["ends_at"] = validated["ends_at"]
        return validated
