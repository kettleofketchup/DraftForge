"""Serializers for event signups and their ledger history."""

from datetime import datetime
from typing import Any

from pydantic import ValidationError
from rest_framework import serializers

from app.models import CustomUser
from common.game import GameType
from common.internal_api.auth import InternalServiceUser
from events.constants import LINE_EXCLUDED_STATUSES, SignupStatus
from events.eligibility.fixes import resolve_reason
from events.eligibility.steam import event_requires_friend_id
from events.eligibility_contract.schemas import ReasonPayload
from events.mmr_suggestions import suggest_mmr
from events.models import Event, EventSignup, SignupLedgerEntry
from events.permissions import has_org_or_league_staff_access, has_series_admin_access
from events.signups.capacity import seat_holding_statuses
from events.signups.history import reduce_history_rules, reduce_history_snapshot
from events.signups.ledger import LedgerEvent, restorable_withdrawals
from events.signups.line import waitlist_ranks
from events.signups.void import VOIDABLE_EVENT_STATES, VOIDABLE_STATUSES
from org.mmr import game_for_event, game_mmrs_prefetch, get_org_mmr, get_org_mmrs
from org.models import OrgUser
from org.models_profiles import PlayerDeadlockProfile, PlayerDotaProfile
from org.permissions import can_view_org_members
from tournament.serializers.users import _serialize_users_with_mmr
from user.cache import serialize_users_core
from user.display_names import user_display_name
from user.serializers import TournamentUserSerializer
from user.steam_verification.permissions import VOUCH_EXCLUDED_STATUSES


def _history_user(
    user: CustomUser | None,
    snapshot: dict[str, Any] | None,
    nicks: dict[int, str | None],
) -> dict[str, Any]:
    if user is not None:
        return {
            "user_id": user.pk,
            "username": user.username,
            "nickname": user.nickname,
            "discordNickname": user.discordNickname,
            "guildNickname": nicks.get(user.pk),
            "avatarUrl": user.avatarUrl,
            "discord_id": str(user.discordId) if user.discordId else None,
        }
    snap = snapshot if isinstance(snapshot, dict) else {}
    discord_id = snap.get("discord_id")
    return {
        "user_id": snap.get("user_id"),
        "username": snap.get("username"),
        "nickname": snap.get("nickname"),
        "discordNickname": None,
        "guildNickname": None,
        "avatarUrl": None,
        "discord_id": str(discord_id) if discord_id else None,
    }


def _current_routes(stored: object, event: Event) -> object:
    try:
        reason = ReasonPayload.model_validate(stored).to_reason()
    except ValidationError:
        return stored
    return resolve_reason(reason, event).as_dict()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class SignupLedgerEntrySerializer(serializers.Serializer):
    """Read-only staff view of one ledger entry; see docs signup-ledger.md."""

    id = serializers.IntegerField(read_only=True)
    occurred_at = serializers.DateTimeField(read_only=True)
    action = serializers.CharField(read_only=True)
    subject = serializers.SerializerMethodField()
    actor = serializers.SerializerMethodField()
    means = serializers.CharField(read_only=True)
    on_behalf = serializers.BooleanField(read_only=True)
    reason = serializers.CharField(read_only=True)
    before = serializers.SerializerMethodField()
    after = serializers.SerializerMethodField()
    rules_overridden = serializers.SerializerMethodField()
    caused_by = serializers.SerializerMethodField()

    def _nicks(self) -> dict[int, str | None]:
        return self.context.get("_history_guild_nicknames") or {}

    def get_subject(self, obj: SignupLedgerEntry) -> dict[str, Any]:
        return _history_user(obj.subject_user, obj.subject_snapshot, self._nicks())

    def get_actor(self, obj: SignupLedgerEntry) -> dict[str, Any]:
        data = _history_user(obj.actor_user, obj.actor_snapshot, self._nicks())
        del data["discord_id"]
        data["role"] = obj.actor_role
        return data

    def get_before(self, obj: SignupLedgerEntry) -> dict[str, Any] | None:
        return reduce_history_snapshot(obj.before, entry_id=obj.pk)

    def get_after(self, obj: SignupLedgerEntry) -> dict[str, Any] | None:
        return reduce_history_snapshot(obj.after, entry_id=obj.pk)

    def get_rules_overridden(self, obj: SignupLedgerEntry) -> list[str]:
        return reduce_history_rules(obj.rules_overridden, entry_id=obj.pk)

    def get_caused_by(self, obj: SignupLedgerEntry) -> int | None:
        return obj.caused_by_id


# Stored by the roster model (#519); not kept current until the placement engine lands.
PLACEMENT_FIELDS = [
    "roster",
    "placement",
    "fill_tier",
    "placement_locked",
    "forced",
    "priority_role_id",
    "placed_at",
]


class EventSignupSerializer(serializers.ModelSerializer):
    username = serializers.SerializerMethodField()
    user_avatar = serializers.CharField(source="user.avatar", read_only=True)
    user_data = serializers.SerializerMethodField()
    dota_profile = serializers.SerializerMethodField()
    org_user_mmr = serializers.SerializerMethodField()
    org_user_game_mmrs = serializers.SerializerMethodField()
    self_reported_rank = serializers.SerializerMethodField()
    self_reported_rank_date = serializers.SerializerMethodField()
    org_user_pk = serializers.SerializerMethodField()
    organization = serializers.IntegerField(
        source="event.organization_id", read_only=True
    )
    suggested_mmr = serializers.SerializerMethodField()
    suggested_mmr_range = serializers.SerializerMethodField()
    suggested_mmr_range_source = serializers.SerializerMethodField()
    holds_seat = serializers.SerializerMethodField()
    unmet_requirements = serializers.SerializerMethodField()
    eligibility_reasons = serializers.SerializerMethodField()
    eligibility_checked_at = serializers.SerializerMethodField()
    line_rank = serializers.SerializerMethodField()
    waitlist_position = serializers.SerializerMethodField()
    can_verify_steam_account = serializers.SerializerMethodField()
    can_void_withdrawal = serializers.SerializerMethodField()
    friend_id_status = serializers.SerializerMethodField()

    class Meta:
        model = EventSignup
        fields = [
            "id",
            "event",
            "organization",
            "user",
            "username",
            "user_avatar",
            "user_data",
            "dota_profile",
            "org_user_mmr",
            "org_user_game_mmrs",
            "self_reported_rank",
            "self_reported_rank_date",
            "org_user_pk",
            "suggested_mmr",
            "suggested_mmr_range",
            "suggested_mmr_range_source",
            "event_team",
            "signup_type",
            "status",
            "waitlist_position",
            *PLACEMENT_FIELDS,
            "holds_seat",
            "unmet_requirements",
            "eligibility_reasons",
            "eligibility_checked_at",
            "can_verify_steam_account",
            "can_void_withdrawal",
            "friend_id_status",
            "created_at",
            "updated_at",
            "signed_up_at",
            "commitment",
            "rsvp_class",
            "first_signed_up_at",
            "line_rank",
        ]
        read_only_fields = [
            "id",
            "user",
            "status",
            "waitlist_position",
            *PLACEMENT_FIELDS,
            "created_at",
            "updated_at",
            "signed_up_at",
            "commitment",
            "rsvp_class",
            "first_signed_up_at",
            "line_rank",
        ]

    def get_line_rank(self, obj: EventSignup) -> int | None:
        if obj.status in LINE_EXCLUDED_STATUSES:
            return None
        if hasattr(obj, "line_rank"):
            return obj.line_rank
        ranks: dict[int, dict[int, int]] = self.context.setdefault(
            "_signup_line_ranks", {}
        )
        if obj.event_id not in ranks:
            rows = (
                EventSignup.objects.nocache()
                .filter(event_id=obj.event_id)
                .in_line_order()
                .values_list("pk", "status")
            )
            in_line = [
                pk for pk, status in rows if status not in LINE_EXCLUDED_STATUSES
            ]
            ranks[obj.event_id] = {pk: i for i, pk in enumerate(in_line, start=1)}
        return ranks[obj.event_id].get(obj.pk)

    def get_waitlist_position(self, obj: EventSignup) -> int | None:
        if obj.status != SignupStatus.WAITLISTED:
            return None
        if hasattr(obj, "waitlist_rank"):
            return obj.waitlist_rank
        ranks: dict[int, dict[int, int]] = self.context.setdefault(
            "_signup_waitlist_ranks", {}
        )
        if obj.event_id not in ranks:
            ranks[obj.event_id] = waitlist_ranks(obj.event)
        return ranks[obj.event_id].get(obj.pk)

    def _batch(self, obj: EventSignup) -> list[EventSignup]:
        parent = self.parent
        if isinstance(parent, serializers.ListSerializer) and parent.instance:
            rows = list(parent.instance)
            if any(row is obj for row in rows):
                return rows
        return [obj]

    def _org_user(self, obj: EventSignup) -> OrgUser | None:
        """The signup user's OrgUser in the event's org, bulk-loaded per list."""
        memo: dict[tuple[int, int], OrgUser | None] = self.context.setdefault(
            "_signup_org_users", {}
        )
        key = (obj.user_id, obj.event.organization_id)
        if key not in memo:
            keys = {(r.user_id, r.event.organization_id) for r in self._batch(obj)}
            keys = (keys - memo.keys()) | {key}
            found = (
                OrgUser.objects.nocache()
                .filter(
                    user_id__in={user_id for user_id, _ in keys},
                    organization_id__in={org_id for _, org_id in keys},
                )
                .select_related("dota_profile", "deadlock_profile")
                .prefetch_related(game_mmrs_prefetch(fresh=True))
            )
            for org_user in found:
                pair = (org_user.user_id, org_user.organization_id)
                if pair in keys:
                    memo[pair] = org_user
            for pair in keys:
                memo.setdefault(pair, None)
        return memo[key]

    def _dota_profile(self, obj: EventSignup) -> PlayerDotaProfile | None:
        if game_for_event(obj.event) != GameType.DOTA2:
            return None
        org_user = self._org_user(obj)
        if org_user is None:
            return None
        try:
            return org_user.dota_profile
        except PlayerDotaProfile.DoesNotExist:
            return None

    def _user_payload(self, obj: EventSignup) -> dict[str, Any]:
        """Serialized user (org-shaped for tournament events), bulk per list."""
        memo: dict[tuple[int | None, int], dict[int, dict[str, Any]]] = (
            self.context.setdefault("_signup_user_payloads", {})
        )
        tournament_id = obj.event.tournament_id
        game_type = game_for_event(obj.event)
        payloads = memo.setdefault((tournament_id, game_type), {})
        if obj.user_id not in payloads:
            user_ids = {
                r.user_id
                for r in self._batch(obj)
                if r.event.tournament_id == tournament_id
                and game_for_event(r.event) == game_type
            } - payloads.keys()
            user_ids.add(obj.user_id)
            if tournament_id is None:
                payloads.update(serialize_users_core(user_ids))
            else:
                rows = _serialize_users_with_mmr(
                    CustomUser.objects.filter(pk__in=user_ids),
                    obj.event.tournament,
                    game_type=game_type,
                    fresh=True,
                )
                payloads.update({row["pk"]: row for row in rows})
            for user_id in user_ids - payloads.keys():
                payloads[user_id] = TournamentUserSerializer(
                    CustomUser.objects.get(pk=user_id)
                ).data
        return payloads[obj.user_id]

    def get_username(self, obj: EventSignup) -> str:
        org_user = self._org_user(obj)
        nick = (
            org_user.guild_nickname
            if org_user and self._viewer_sees_org_mmr(obj)
            else None
        )
        return user_display_name(obj.user, guild_nickname=nick)

    def get_user_data(self, obj: EventSignup) -> dict[str, Any]:
        data = dict(self._user_payload(obj))
        if obj.event.tournament_id is None:
            org_user = self._org_user(obj)
            data["guildNickname"] = org_user.guild_nickname if org_user else None
        if not self._viewer_sees_org_mmr(obj):
            for key in (
                "guildNickname",
                "mmr",
                "league_mmr",
                "mmr_game_type",
                "game_mmrs",
            ):
                data.pop(key, None)
        data["steam_account_verified_org_name"] = (
            obj.user.steam_account_verified_org_name
            if self._viewer_sees_eligibility(obj)
            else None
        )
        return data

    def get_can_verify_steam_account(self, signup: EventSignup) -> bool:
        request = self.context.get("request")
        if (
            request is None
            or not request.user.is_authenticated
            or isinstance(request.user, InternalServiceUser)
        ):
            return False
        viewer = request.user
        if viewer.pk == signup.user_id or not self._org_or_league_staff(signup):
            return False
        if viewer.is_staff or viewer.is_superuser:
            return True
        return signup.self_made and signup.status not in VOUCH_EXCLUDED_STATUSES

    def get_can_void_withdrawal(self, signup: EventSignup) -> bool:
        if (
            signup.status not in VOIDABLE_STATUSES
            or signup.event.state not in VOIDABLE_EVENT_STATES
            or not self._viewer_is_event_staff(signup)
        ):
            return False
        memo: dict[int, bool] = self.context.setdefault("_signup_voidable", {})
        if signup.pk not in memo:
            batch = [
                row
                for row in self._batch(signup)
                if row.status in VOIDABLE_STATUSES and row.pk not in memo
            ]
            for pk, entry in restorable_withdrawals(batch).items():
                memo[pk] = entry is not None
        return memo[signup.pk]

    def get_holds_seat(self, signup: EventSignup) -> bool:
        return signup.status in seat_holding_statuses(signup.event)

    def _viewer_sees_eligibility(self, signup: EventSignup) -> bool:
        """The signup owner, event staff and internal services only."""
        request = self.context.get("request")
        if request is None:
            return False
        user = request.user
        if isinstance(user, InternalServiceUser):
            return True
        if not user.is_authenticated:
            return False
        if user.pk == signup.user_id:
            return True
        return self._viewer_is_event_staff(signup)

    def _org_or_league_staff(self, signup: EventSignup) -> bool:
        cache: dict[int, bool] = self.context.setdefault("_org_or_league_staff", {})
        if signup.event_id not in cache:
            cache[signup.event_id] = has_org_or_league_staff_access(
                self.context["request"].user, signup.event
            )
        return cache[signup.event_id]

    def _viewer_is_event_staff(self, signup: EventSignup) -> bool:
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return False
        user = request.user
        cache: dict[int, bool] = self.context.setdefault("_event_staff", {})
        if signup.event_id not in cache:
            cache[signup.event_id] = self._org_or_league_staff(
                signup
            ) or has_series_admin_access(user, signup.event)
        return cache[signup.event_id]

    def get_unmet_requirements(self, signup: EventSignup) -> list[str]:
        if not self._viewer_sees_eligibility(signup):
            return []
        return list(signup.unmet_requirements or [])

    def get_friend_id_status(self, signup: EventSignup) -> str | None:
        if not self._viewer_sees_eligibility(signup) or not event_requires_friend_id(
            signup.event
        ):
            return None
        if signup.user.steam_account_not_found:
            return "not_found"
        if signup.user.steam_account_unconfirmed:
            return "unconfirmed"
        return None

    def get_eligibility_reasons(self, signup: EventSignup) -> list[dict[str, Any]]:
        if not self._viewer_sees_eligibility(signup):
            return []
        return [
            _current_routes(stored, signup.event)
            for stored in signup.eligibility_reasons or []
        ]

    def get_eligibility_checked_at(self, signup: EventSignup) -> str | None:
        checked = signup.eligibility_checked_at
        if checked is None or not self._viewer_sees_eligibility(signup):
            return None
        return serializers.DateTimeField().to_representation(checked)

    def get_dota_profile(self, obj: EventSignup) -> dict[str, Any] | None:
        """DotaProfile data for Dota 2 events only, if the user has one in the org."""
        profile = self._dota_profile(obj)
        if profile is None:
            return None
        org_user = profile.org_user
        return {
            "positions": {
                "pos_1": profile.pos_1,
                "pos_2": profile.pos_2,
                "pos_3": profile.pos_3,
                "pos_4": profile.pos_4,
                "pos_5": profile.pos_5,
            },
            "rank_status": profile.rank_status,
            "rank_medal": profile.rank_medal,
            "mmr": profile.mmr,
            "rank_screenshot": profile.rank_screenshot or None,
            "battlecup_screenshot": profile.battlecup_screenshot or None,
            "battle_cup_tier": profile.battle_cup_tier,
            "rank_proof_validated_at": _iso(profile.rank_proof_validated_at),
            "battlecup_proof_validated_at": _iso(profile.battlecup_proof_validated_at),
            "mmr_verified_at": _iso(org_user.dota_mmr_last_verified)
            if org_user.has_active_dota_mmr
            else None,
        }

    def get_org_user_mmr(self, obj: EventSignup) -> int | None:
        """Return the OrgUser MMR for this user in the event's org.

        We surface any non-zero MMR for display purposes regardless of the
        has_active_dota_mmr flag — that flag is for requirements gating
        (auto-approve), not for whether the value is shown. Hidden from
        viewers who may not see the org's member list.
        """
        if not self._viewer_sees_org_mmr(obj):
            return None
        return get_org_mmr(self._org_user(obj), game_for_event(obj.event)) or None

    def get_org_user_game_mmrs(self, obj: EventSignup) -> dict[str, int] | None:
        if not self._viewer_sees_org_mmr(obj):
            return None
        org_user = self._org_user(obj)
        if org_user is None:
            return None
        return {str(game): mmr for game, mmr in get_org_mmrs(org_user).items()}

    def _deadlock_profile(self, obj: EventSignup) -> PlayerDeadlockProfile | None:
        if game_for_event(obj.event) != GameType.DEADLOCK:
            return None
        if not self._viewer_sees_org_mmr(obj):
            return None
        org_user = self._org_user(obj)
        if org_user is None:
            return None
        try:
            return org_user.deadlock_profile
        except PlayerDeadlockProfile.DoesNotExist:
            return None

    def get_self_reported_rank(self, obj: EventSignup) -> str | None:
        profile = self._deadlock_profile(obj)
        return (profile.rank or None) if profile else None

    def get_self_reported_rank_date(self, obj: EventSignup) -> str | None:
        profile = self._deadlock_profile(obj)
        if profile is None or profile.rank_date is None:
            return None
        return profile.rank_date.isoformat()

    def _viewer_sees_org_mmr(self, obj: EventSignup) -> bool:
        request = self.context.get("request")
        if request is None:
            return False
        user = request.user
        if isinstance(user, InternalServiceUser):
            return True
        if user.is_authenticated and user.pk == obj.user_id:
            return True
        cache: dict[int, bool] = self.context.setdefault("_org_mmr_visible", {})
        org_id = obj.event.organization_id
        if org_id not in cache:
            cache[org_id] = can_view_org_members(user, org_id)
        return cache[org_id]

    def get_org_user_pk(self, obj: EventSignup) -> int | None:
        """Return the OrgUser pk for this user in the event's org.

        Frontend caches this alongside org_user_mmr so the user-cache entry's
        org-scoped slot can be hydrated without a separate org-users fetch.
        """
        org_user = self._org_user(obj)
        return org_user.pk if org_user else None

    def get_suggested_mmr(self, obj: EventSignup) -> int | None:
        return self._mmr_suggestion(obj)["default"]

    def get_suggested_mmr_range(self, obj: EventSignup) -> list[int] | None:
        return self._mmr_suggestion(obj)["range"]

    def get_suggested_mmr_range_source(self, obj: EventSignup) -> str:
        return self._mmr_suggestion(obj)["range_source"]

    def _mmr_suggestion(self, obj: EventSignup) -> dict[str, Any]:
        """Memoize the suggest_mmr result per signup instance."""
        if hasattr(obj, "_mmr_suggestion_cache"):
            return obj._mmr_suggestion_cache
        game_type = game_for_event(obj.event)
        prior_mmr = None
        if self._viewer_sees_org_mmr(obj):
            prior_mmr = get_org_mmr(self._org_user(obj), game_type) or None
        if game_type == GameType.DOTA2:
            suggestion = suggest_mmr(self._dota_profile(obj), prior_mmr)
        else:
            suggestion = {
                "default": prior_mmr,
                "default_source": "prior" if prior_mmr is not None else "none",
                "range": None,
                "range_source": "none",
            }
        obj._mmr_suggestion_cache = suggestion
        return suggestion


class OrgSignupLedgerEntrySerializer(SignupLedgerEntrySerializer):
    """Org-wide raw ledger row; needs ``context["ledger_events"]``."""

    event_id = serializers.IntegerField(read_only=True)
    organization_id = serializers.IntegerField(read_only=True)
    event = serializers.SerializerMethodField()

    def get_subject(self, obj: SignupLedgerEntry) -> dict[str, Any] | None:
        snap = obj.subject_snapshot
        if obj.subject_user is None and not (
            isinstance(snap, dict) and snap.get("user_id") is not None
        ):
            return None
        return super().get_subject(obj)

    def get_event(self, obj: SignupLedgerEntry) -> dict[str, Any] | None:
        events: dict[int, LedgerEvent] = self.context.get("ledger_events") or {}
        event = events.get(obj.event_id)
        if event is None:
            return None
        return {
            "name": event.name,
            "state": event.state,
            "scheduled_at": (
                serializers.DateTimeField().to_representation(event.scheduled_at)
                if event.scheduled_at is not None
                else None
            ),
        }


class SpotTransferRequestSerializer(serializers.Serializer):
    recipient_user_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
