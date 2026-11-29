from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from cacheops import cached_as
from celery import current_app
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import FieldDoesNotExist
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models, transaction
from django.db.models import (
    Count,
    Exists,
    F,
    Min,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
)
from django.db.models.functions import Abs, Coalesce, Now
from django.http import Http404, QueryDict
from django.utils import timezone
from django.utils import timezone as tz
from pydantic import ValidationError as PydanticValidationError
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import (
    NotAuthenticated,
    PermissionDenied,
    ValidationError,
)
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer
from rest_framework.utils.serializer_helpers import ReturnDict, ReturnList
from rest_framework.views import APIView

from app.cache_utils import invalidate_after_commit, invalidate_obj
from app.models import CustomUser
from discordbot.models import (
    DiscordEvent,
    DiscordEventDM,
    DiscordEventLog,
    DiscordEventMsgAnnouncement,
    DiscordEventMsgSignup,
    DiscordMessageLog,
    DMType,
)
from discordbot.permissions import service as permission_service
from discordbot.permissions.actions import EVENT_ACTIONS, PUBLIC_PREVIEW_ACTIONS
from discordbot.permissions.schemas import PermissionChecksRequest
from discordbot.serializers_discord_event import DiscordEventDetailSerializer
from discordbot.services.permissions import (
    DiscordPermissionRefreshThrottle,
    validation_error_details,
)
from discordbot.signup_delivery import ResetOutcome, reset_signup_delivery
from draft.models import Draft, HeroDraft
from events.admission import SignupRefused, ensure_self_serve
from events.capacity import with_signup_counts
from events.completion import close_event
from events.constants import ActorRole, Commitment, EventState, SignupAction
from events.discord import notify_create_discord_event, notify_signup_changed
from events.discord.channels import (
    attendance_reminder_channel,
    profile_reminder_channel,
)
from events.discord.gates import initial_state_for_new_event
from events.discord.permissions import preview_event_checks, saved_event_checks
from events.discord.preview import PreviewInputError, build_discord_preview
from events.discord.preview_schema import DiscordPreviewRequest
from events.discord.state import signup_list_queryset
from events.eligibility import (
    EligibilityResult,
    evaluate_signup,
    has_registered_steam_id,
    precheck_friend_id,
    recheck_signup,
)
from events.exceptions import SpotTransferRefused
from events.history import (
    HISTORY_MAX_PAGE_SIZE,
    HISTORY_PAGE_SIZE,
    MAX_DB_INT,
    HistoryCursor,
    decode_history_cursor,
    history_after_q,
    signup_history_queryset,
)
from events.ledger import SignupActor
from events.models import (
    Event,
    EventRepeater,
    EventSignup,
    EventTeam,
    EventVoicePresence,
    OrgEventDefaults,
    ReadyCheck,
    ReadyCheckEntry,
    RepeaterSubscription,
)
from events.overrides import parse_override_request, parse_staff_reason
from events.permissions import has_event_operator_access, has_event_staff_access
from events.ready_check import (
    READY_CHECK_HELD_MESSAGE,
    ConfirmResult,
    NotHeldError,
    cancel_ready_check,
    close_for_start,
    close_ready_check,
    confirm_ready,
    enter_roll_call,
    escalate_ready_check,
    live_ready_check,
    lock_event,
    open_ready_check,
    refused_confirm_message,
    resolve_held_ready_check,
    staff_confirm_signup,
)
from events.ready_check_constants import ReadyCheckConfirmVia, ReadyCheckPhase
from events.ready_check_core import LIVE_PHASES
from events.reopen import ReopenNotPermitted
from events.roster import RosterSyncResult
from events.schemas import SignupInputPatch
from events.serializers import (
    CancelEventSerializer,
    EventRepeaterSerializer,
    EventRepeaterSlimSerializer,
    EventSerializer,
    EventSignupSerializer,
    EventSlimSerializer,
    EventStaffUserSerializer,
    EventTeamSerializer,
    OneOffEventCreateSerializer,
    OrgEventDefaultsSerializer,
    ReadyCheckConfirmInputSerializer,
    ReadyCheckEntrySerializer,
    ReadyCheckResolveInputSerializer,
    ReadyCheckSerializer,
    RepeaterSubscriptionSerializer,
    SignupLedgerEntrySerializer,
    SpotTransferRequestSerializer,
    VoicePresenceOverrideInputSerializer,
)
from events.services import (
    REPEATER_SCHEDULE_FIELDS,
    TRANSFER_REFUSAL_MESSAGES,
    OccurrenceCollision,
    SignupRecordsConflict,
    SignupRecordsPermissionError,
    apply_signup_input,
    approve_signup,
    cancel_event,
    cancel_signup,
    changed_draft_option_fields,
    create_off_schedule_event,
    create_tentative_signup,
    create_tournament_for_event,
    demote_to_waitlist,
    ensure_discord_event,
    ensure_tournament_with_signups,
    event_draft_option_values,
    finalize_event_tournament,
    is_registered_for_event,
    log_lobby_password_changed,
    process_rsvp,
    regenerate_event_lobby_password,
    reinstate_signup,
    reject_signup,
    resolve_or_create_org_user,
    restart_event_tournament,
    staff_add_signup,
    sync_event_roster,
    sync_future_events,
    sync_tournament_from_event,
    teardown_event,
    teardown_event_repeater,
    transfer_spot,
    unconfirm_signup,
)
from events.services import void_withdrawal as void_withdrawal_service
from events.signup_schedule import SIGNUP_OPEN_POLICY_FIELDS
from events.utils import starts_in_future
from events.voice_presence import set_presence_manually, voice_feed_age_seconds
from lobby.passwords import PasswordMode
from org.display_names import guild_nicknames
from org.feature_errors import not_permitted
from org.mmr import OrgMmrError, game_for_event, validate_org_mmr
from org.models import Organization, OrgLog, OrgUser, OrgUserGameMmr
from org.permissions import (
    has_org_admin_access,
    has_org_staff_access,
)
from org.standing import api as standing
from telemetry.logging import get_logger
from tournament.listing import build_cursor_envelope
from tournament.models import Game
from user.models import BaseUserProfile, DotaUserProfile
from user.querysets import with_user_profiles

logger = get_logger(__name__)


class IsOrgStaff(permissions.BasePermission):
    def has_object_permission(self, request: Request, view: APIView, obj: Any) -> bool:
        org = getattr(obj, "organization", None)
        if org is None and hasattr(obj, "event"):
            org = obj.event.organization
        return org and has_org_staff_access(request.user, org)


def with_event_staff(qs: QuerySet[Event]) -> QuerySet[Event]:
    return (
        qs.select_related("host__base_profile")
        .prefetch_related(
            Prefetch("helpers", queryset=with_user_profiles(CustomUser.objects.all()))
        )
        .nocache()
    )


def _attach_user_can_manage(
    payload: dict[str, Any] | list[dict[str, Any]], user: CustomUser | AnonymousUser
) -> dict[str, Any] | list[dict[str, Any]]:
    """Set per-request viewer fields on a serialized Event payload (or list of them).

    Sets user_can_manage, user_can_manage_event_staff and user_is_event_operator,
    plus manage_viewer_pk: the viewer the flags were computed for (None for
    anonymous, who keep the serializer's False defaults).

    Called AFTER cached_as serves a payload, so the cache itself stays user-agnostic.
    The Event instances are looked up by id from the payload; one batched query
    covers both list and single-item cases.
    """
    items = payload if isinstance(payload, list) else [payload]
    viewer_pk = user.pk if user and user.is_authenticated else None
    for p in items:
        p["manage_viewer_pk"] = viewer_pk
    if viewer_pk is None or not items:
        return payload
    events_by_pk = {
        e.pk: e
        for e in Event.objects.filter(pk__in=[p["id"] for p in items])
        .select_related("organization", "tournament_league")
        .annotate(
            user_is_helper=Exists(
                Event.helpers.through.objects.filter(
                    event_id=OuterRef("pk"), customuser_id=user.pk
                )
            )
        )
    }
    admin_by_org: dict[int, bool] = {}
    for p in items:
        ev = events_by_pk.get(p["id"])
        if ev is not None:
            p["user_can_manage"] = has_event_staff_access(user, ev)
            p["user_is_event_operator"] = (
                p["user_can_manage"] or ev.host_id == user.pk or ev.user_is_helper
            )
            if ev.organization_id not in admin_by_org:
                admin_by_org[ev.organization_id] = has_org_admin_access(
                    user, ev.organization
                )
            p["user_can_manage_event_staff"] = admin_by_org[ev.organization_id]
    return payload


def _event_payload(event_pk: int, user: CustomUser) -> dict[str, Any]:
    qs = with_event_staff(with_signup_counts(Event.objects.filter(pk=event_pk)))
    data = EventSerializer(qs.first()).data
    _attach_user_can_manage(data, user)
    return data


def _attach_is_subscribed(
    items: list[dict[str, Any]], user: CustomUser | AnonymousUser
) -> None:
    """Set the per-user is_subscribed on series payloads served from the shared cache."""
    subscribed: set[int] = set()
    if user.is_authenticated:
        subscribed = set(
            RepeaterSubscription.objects.nocache()
            .filter(user=user)
            .values_list("event_repeater_id", flat=True)
        )
    for item in items:
        item["is_subscribed"] = item["id"] in subscribed


def _roster_sync_payload(
    event: Event, synced: RosterSyncResult, user: CustomUser
) -> dict[str, Any]:
    data = _event_payload(event.pk, user)
    data["roster_kept_on_team"] = [member.pk for member in synced.kept_on_team]
    return data


NO_READY_CHECK_MESSAGE = "There is no ready check for this event."
SELF_NOT_IN_CHECK_MESSAGE = "You are not in the ready check for this event."
MEMBER_NOT_IN_CHECK_MESSAGE = "That member is not in the ready check for this event."
START_MENTION_NO_SIGNUP_POST_DESCRIPTION = (
    'Needs a signup post: enable "Post event signup embed" with a channel, '
    "or a pre-day announcement with a channel"
)


def _ready_check_data(check_pk: int | None) -> dict[str, Any] | None:
    if check_pk is None:
        return None
    check = (
        ReadyCheck.objects.nocache()
        .select_related("opened_by__base_profile", "resolved_by__base_profile")
        .prefetch_related(
            Prefetch(
                "entries",
                queryset=with_user_profiles(
                    ReadyCheckEntry.objects.order_by("pk"), "user"
                ),
            )
        )
        .get(pk=check_pk)
    )
    return ReadyCheckSerializer(check).data


def _live_check_pk(event: Event) -> int | None:
    return (
        ReadyCheck.objects.filter(event_id=event.pk, phase__in=LIVE_PHASES)
        .values_list("pk", flat=True)
        .first()
    )


def _ready_check_conflict(
    code: str, error: str, *, host: CustomUser | None = None, with_host: bool = False
) -> Response:
    body: dict[str, Any] = {"code": code, "error": error}
    if with_host:
        body["host"] = EventStaffUserSerializer(host).data if host else None
    return Response(body, status=status.HTTP_409_CONFLICT)


def _confirm_response(
    event: Event,
    user: CustomUser | None,
    *,
    via: ReadyCheckConfirmVia,
    actor: SignupActor,
    not_in_check_message: str,
    reason: str = "",
) -> Response:
    host: CustomUser | None = event.host
    with transaction.atomic():
        locked = lock_event(event)
        check = live_ready_check(locked, lock=True)
        if check is None:
            return _ready_check_conflict(
                "no_ready_check", NO_READY_CHECK_MESSAGE, host=host, with_host=True
            )
        result = (
            confirm_ready(event, user, via=via, actor=actor, reason=reason)
            if user is not None
            else ConfirmResult.NOT_IN_CHECK
        )
        held = check.phase == ReadyCheckPhase.HELD
    if result == ConfirmResult.NOT_IN_CHECK:
        return _ready_check_conflict(
            "not_in_check", not_in_check_message, host=host, with_host=True
        )
    if result == ConfirmResult.CLOSED:
        return _ready_check_conflict(
            "ready_check_closed",
            refused_confirm_message(event, held=held),
            host=host,
            with_host=True,
        )
    assert user is not None
    entry = with_user_profiles(ReadyCheckEntry.objects.all(), "user").get(
        ready_check_id=check.pk, user_id=user.pk
    )
    return Response(
        {"result": str(result), "entry": ReadyCheckEntrySerializer(entry).data}
    )


def _require_event_staff_manager(user: CustomUser, event: Event) -> None:
    if not user.is_authenticated:
        raise NotAuthenticated()
    if not has_org_admin_access(user, event.organization):
        raise not_permitted()


class EventStaffInputSerializer(serializers.Serializer):
    host_id = serializers.IntegerField(allow_null=True)
    helper_ids = serializers.ListField(
        child=serializers.IntegerField(), allow_empty=True
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        host_id: int | None = attrs["host_id"]
        helper_ids: list[int] = list(dict.fromkeys(attrs["helper_ids"]))
        if host_id is not None and host_id in helper_ids:
            raise serializers.ValidationError(
                {"helper_ids": "The host cannot also be a helper."}
            )
        wanted = set(helper_ids) | ({host_id} if host_id is not None else set())
        found = set(
            CustomUser.objects.nocache()
            .filter(pk__in=wanted)
            .values_list("pk", flat=True)
        )
        missing = sorted(wanted - found)
        if missing:
            raise serializers.ValidationError({"users": f"Unknown user ids: {missing}"})
        attrs["helper_ids"] = helper_ids
        return attrs


def _pk_or_none(pk: str | None) -> int | None:
    """The URL pk as an int; the router accepts any non-slash text."""
    try:
        return int(pk) if pk is not None else None
    except ValueError:
        return None


def _bounded_int(text: str, low: int, high: int) -> int | None:
    try:
        value = int(text)
    except ValueError:
        return None
    return value if low <= value <= high else None


def _history_params(
    params: QueryDict,
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    parsed: dict[str, Any] = {
        "user_id": None,
        "action": None,
        "cursor": None,
        "page_size": HISTORY_PAGE_SIZE,
    }
    errors: dict[str, list[str]] = {}
    if user := params.get("user"):
        parsed["user_id"] = _bounded_int(user, 1, MAX_DB_INT)
        if parsed["user_id"] is None:
            errors["user"] = ["Invalid user."]
    if action_value := params.get("action"):
        if action_value in SignupAction.values:
            parsed["action"] = action_value
        else:
            errors["action"] = ["Invalid action."]
    if token := params.get("cursor"):
        try:
            parsed["cursor"] = decode_history_cursor(token)
        except ValueError:
            errors["cursor"] = ["Invalid cursor."]
    if size := params.get("page_size"):
        parsed["page_size"] = _bounded_int(size, 1, HISTORY_MAX_PAGE_SIZE)
        if parsed["page_size"] is None:
            errors["page_size"] = ["Invalid page size."]
    return parsed, errors


def _no_lobby_password() -> Response:
    # 404 rather than 403: do not reveal to outsiders that a password exists.
    return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)


def _staff_lobby_password(event: Event) -> dict:
    """The event's password settings for org staff.

    `source` is `series` while the event matches its series (an on-schedule
    event with the same mode and, when fixed, the same password): the next
    series save keeps it as it is. Otherwise `event`.
    """
    repeater = event.event_repeater
    from_series = (
        repeater is not None
        and not event.is_off_schedule
        and event.dota_lobby_password_mode == repeater.dota_lobby_password_mode
        and (
            event.dota_lobby_password_mode == PasswordMode.RANDOM
            or event.dota_lobby_password == repeater.dota_lobby_password
        )
    )
    return {
        "mode": event.dota_lobby_password_mode,
        "password": event.dota_lobby_password,
        "source": "series" if from_series else "event",
        "can_manage": True,
    }


class EventRepeaterViewSet(viewsets.ModelViewSet):
    serializer_class = EventRepeaterSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def get_serializer_class(self) -> type[BaseSerializer]:
        if self.action == "list":
            return EventRepeaterSlimSerializer
        return EventRepeaterSerializer

    def check_object_permissions(self, request: Request, obj: EventRepeater) -> None:
        super().check_object_permissions(request, obj)
        if self.action in ("update", "partial_update", "destroy"):
            if not has_org_staff_access(request.user, obj.organization):
                self.permission_denied(request)

    def perform_destroy(self, instance: EventRepeater) -> None:
        teardown_event_repeater(instance, actor=self.request.user)

    def get_queryset(self) -> QuerySet[EventRepeater]:
        # cacheops can't see the select_related org join; the views' cached_as
        # blocks do the caching.
        qs = (
            EventRepeater.objects.nocache()
            .select_related("organization", "tournament_league", "created_by")
            .annotate(
                subscriber_count=Count("subscriptions"),
                next_event_date=Min(
                    "events__scheduled_at",
                    filter=Q(
                        events__state__in=[
                            EventState.UPCOMING,
                            EventState.SIGNUPS_OPEN,
                        ]
                    ),
                ),
            )
        )
        org_id = self.request.query_params.get("organization")
        if org_id:
            qs = qs.filter(organization_id=org_id)
        is_active = self.request.query_params.get("is_active")
        if is_active == "true":
            qs = qs.filter(is_active=True)
        elif is_active == "false":
            qs = qs.filter(is_active=False)
        return qs

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        cache_key = f"repeater_list:{request.get_full_path()}"

        @cached_as(
            EventRepeater,
            Event,
            RepeaterSubscription,
            Organization,
            extra=cache_key,
            timeout=60 * 60,
        )
        def get_data() -> ReturnList:
            queryset = self.filter_queryset(self.get_queryset())
            serializer = self.get_serializer(queryset, many=True)
            return serializer.data

        data = [dict(item) for item in get_data()]
        _attach_is_subscribed(data, request.user)
        return Response(data)

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        pk = kwargs.get("pk")
        cache_key = f"repeater_detail:{pk}"

        @cached_as(
            EventRepeater.objects.filter(pk=pk),
            Event.objects.filter(event_repeater_id=pk),
            RepeaterSubscription.objects.filter(event_repeater_id=pk),
            Organization,
            keep_fresh=True,
            extra=cache_key,
            timeout=60 * 60,
        )
        def get_data() -> ReturnDict:
            instance = self.get_object()
            return self.get_serializer(instance).data

        data = dict(get_data())
        _attach_is_subscribed([data], request.user)
        return Response(data)

    def perform_create(self, serializer: EventRepeaterSerializer) -> None:
        org = serializer.validated_data.get("organization")
        if not has_org_staff_access(self.request.user, org):
            raise PermissionDenied("You do not have staff access to this organization.")
        repeater = serializer.save(created_by=self.request.user)
        invalidate_after_commit(repeater)

    def perform_update(self, serializer: EventRepeaterSerializer) -> None:
        # A schedule change realigns occurrences; is_active is included so an
        # unpausing PATCH realigns like the reactivate button.
        before = {
            f: getattr(serializer.instance, f)
            for f in (*REPEATER_SCHEDULE_FIELDS, *SIGNUP_OPEN_POLICY_FIELDS)
        }
        repeater = serializer.save()
        schedule_changed = any(
            before[f] != getattr(repeater, f) for f in REPEATER_SCHEDULE_FIELDS
        )
        policy_changed = any(
            before[f] != getattr(repeater, f) for f in SIGNUP_OPEN_POLICY_FIELDS
        )
        future_events = sync_future_events(
            repeater,
            realign_schedule=schedule_changed,
            policy_changed=policy_changed,
        )
        invalidate_after_commit(repeater, *future_events)

    @action(
        detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated]
    )
    def subscribe(self, request: Request, pk: str | None = None) -> Response:
        """Subscribe to event notifications for this repeater.
        Any authenticated user can subscribe (not limited to org staff).
        """
        repeater = self.get_object()
        _, created = RepeaterSubscription.objects.get_or_create(
            event_repeater=repeater, user=request.user
        )
        if created:
            invalidate_obj(repeater)
            return Response({"detail": "Subscribed"}, status=status.HTTP_201_CREATED)
        return Response({"detail": "Already subscribed"}, status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"])
    def subscribers(self, request: Request, pk: str | None = None) -> Response:
        """List all subscribers for this repeater."""
        repeater = self.get_object()
        if not has_event_staff_access(request.user, repeater):
            return Response(status=status.HTTP_403_FORBIDDEN)
        # RepeaterSubscriptionSerializer reads user.nickname + user.avatar,
        # which go through the @property on CustomUser → base_profile. Without
        # this prefetch the list view is N+1 cold-cache.
        subs = with_user_profiles(
            RepeaterSubscription.objects.filter(event_repeater=repeater), "user"
        )
        return Response(RepeaterSubscriptionSerializer(subs, many=True).data)

    @action(
        detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated]
    )
    def unsubscribe(self, request: Request, pk: str | None = None) -> Response:
        """Unsubscribe from event notifications for this repeater."""
        repeater = self.get_object()
        deleted, _ = RepeaterSubscription.objects.filter(
            event_repeater=repeater, user=request.user
        ).delete()
        if deleted:
            invalidate_obj(repeater)
        return Response({"detail": "Unsubscribed"}, status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["post"],
        url_path="create-event",
        permission_classes=[permissions.IsAuthenticated],
    )
    def create_event(self, request: Request, pk: str | None = None) -> Response:
        """Create a single off-schedule ("one-off") event from this series."""

        repeater = self.get_object()
        if not has_org_staff_access(request.user, repeater.organization):
            return Response(
                {"detail": "You do not have staff access to this organization."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = OneOffEventCreateSerializer(
            data=request.data, context={"repeater": repeater, "request": request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            event = create_off_schedule_event(
                repeater,
                scheduled_at=data["scheduled_at"],
                created_by=request.user,
                overrides=data.get("overrides") or {},
            )
        except OccurrenceCollision as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

        if (
            initial_state_for_new_event(bool(data.get("open_signups")))
            == EventState.SIGNUPS_OPEN
        ):
            try:
                event.transition_state(EventState.SIGNUPS_OPEN)
            except ValueError:
                pass

        invalidate_after_commit(repeater, event)
        logger.info(
            "off_schedule_event_endpoint",
            system="events",
            subsystem="views",
            repeater_id=repeater.pk,
            event_id=event.pk,
        )
        return Response(
            EventSerializer(event, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["get"],
        url_path="lobby-password",
        permission_classes=[permissions.IsAuthenticated],
    )
    def lobby_password(self, request: Request, pk: str | None = None) -> Response:
        """The series' lobby password mode and fixed password (org staff only).

        Never cached. Writes go through the series PATCH (write-only field).
        """
        repeater = EventRepeater.objects.nocache().filter(pk=_pk_or_none(pk)).first()
        if repeater is None or not has_org_staff_access(
            request.user, repeater.organization
        ):
            return _no_lobby_password()
        fixed = repeater.dota_lobby_password_mode == PasswordMode.FIXED
        return Response(
            {
                "mode": repeater.dota_lobby_password_mode,
                "password": repeater.dota_lobby_password if fixed else None,
                "can_manage": True,
            }
        )

    @action(
        detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated]
    )
    def reactivate(self, request: Request, pk: str | None = None) -> Response:
        """Reactivate a paused series and realign its upcoming events."""
        repeater = self.get_object()
        if not has_org_staff_access(request.user, repeater.organization):
            return Response(
                {"detail": "You do not have staff access to this organization."},
                status=status.HTTP_403_FORBIDDEN,
            )

        before = set(
            Event.objects.filter(event_repeater=repeater).values_list("pk", flat=True)
        )
        if not repeater.is_active:
            repeater.is_active = True
            repeater.save(update_fields=["is_active", "updated_at"])

        # realign_schedule=True, not the bare generator: a schedule edit made
        # while paused would otherwise leave stale rows alongside new ones.
        touched = sync_future_events(repeater, realign_schedule=True)
        after = set(
            Event.objects.filter(event_repeater=repeater).values_list("pk", flat=True)
        )
        created_count = len(after - before)

        if created_count:
            detail = f"Series reactivated. {created_count} upcoming event(s) created."
        elif repeater.ends_at and repeater.ends_at < timezone.localdate():
            detail = (
                "Series reactivated, but no events were created because its "
                "end date has passed."
            )
        else:
            detail = "Series reactivated. No new events were due."

        invalidate_after_commit(repeater, *touched)
        logger.info(
            "repeater_reactivated",
            system="events",
            subsystem="views",
            repeater_id=repeater.pk,
            created_count=created_count,
        )
        return Response(
            {"detail": detail, "created_count": created_count, "is_active": True},
            status=status.HTTP_200_OK,
        )


_CONCURRENTLY_WRITTEN_EVENT_FIELDS = [
    "state",
    "contributions_awarded_at",
    "conduct_finalized_at",
    "host",
]


def _event_field_values(event: Event, names: Iterable[str]) -> dict[str, object]:
    values: dict[str, object] = {}
    for name in names:
        try:
            field = Event._meta.get_field(name)
        except FieldDoesNotExist:
            continue
        if field.concrete and not field.many_to_many:
            values[name] = getattr(event, field.attname)
    return values


_SIGNUP_INTENT_COMMITMENT: dict[str, Commitment] = {
    "rsvp": Commitment.MAIN,
    "tentative": Commitment.MAYBE,
}


def _intent_commitment(intent: object) -> Commitment:
    if isinstance(intent, str):
        return _SIGNUP_INTENT_COMMITMENT.get(intent, Commitment.MAIN)
    return Commitment.MAIN


def _signup_refusal(
    event: Event,
    user: CustomUser,
    intent: object,
    error: str,
    result: EligibilityResult | None = None,
) -> Response:
    if result is None:
        result = evaluate_signup(event, user, intent=_intent_commitment(intent))
    return Response(
        {"error": error, "reasons": result.as_dicts()},
        status=status.HTTP_400_BAD_REQUEST,
    )


def _parse_datetime_param(params: QueryDict, name: str) -> datetime | None:
    raw = params.get(name)
    if not raw:
        return None
    try:
        return models.DateTimeField().to_python(raw)
    except DjangoValidationError:
        raise ValidationError({name: f"Invalid ISO 8601 datetime: {raw!r}"}) from None


class EventViewSet(viewsets.ModelViewSet):
    serializer_class = EventSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def get_serializer_class(self) -> type[BaseSerializer]:
        if self.action == "list":
            return EventSlimSerializer
        return EventSerializer

    def get_queryset(self) -> QuerySet[Event]:
        qs = with_signup_counts(
            Event.objects.select_related(
                "organization", "tournament_league", "created_by", "tournament"
            )
        )
        if self.action != "list":
            qs = with_event_staff(qs)
        params = self.request.query_params

        org_id = params.get("organization")
        if org_id:
            qs = qs.filter(organization_id=org_id)

        state = params.get("state")
        states = params.get("states")
        if states:
            qs = qs.filter(state__in=states.split(","))
        elif state:
            qs = qs.filter(state=state)

        search = params.get("search")
        if search:
            qs = qs.filter(
                Q(name__icontains=search) | Q(organization__name__icontains=search)
            )

        repeater_id = params.get("event_repeater")
        if repeater_id:
            qs = qs.filter(event_repeater_id=repeater_id)

        # Date range filters (ISO format)
        scheduled_before = _parse_datetime_param(params, "scheduled_before")
        if scheduled_before:
            qs = qs.filter(scheduled_at__lt=scheduled_before)
        stale_before = _parse_datetime_param(params, "stale_before")
        if stale_before:
            qs = qs.annotate(_end=Coalesce("ends_at", "scheduled_at")).filter(
                _end__lt=stale_before
            )
        scheduled_after = _parse_datetime_param(params, "scheduled_after")
        if scheduled_after:
            qs = qs.filter(scheduled_at__gte=scheduled_after)

        # Filter by signups_open_at (for open_scheduled_signups task)
        signups_due_before = _parse_datetime_param(params, "signups_due_before")
        if signups_due_before:
            qs = qs.filter(
                signups_open_at__isnull=False, signups_open_at__lte=signups_due_before
            )

        has_repeater = params.get("has_repeater")
        if has_repeater == "true":
            qs = qs.filter(event_repeater__isnull=False)

        has_announcement_channel = params.get("has_announcement_channel")
        if has_announcement_channel == "true":
            qs = qs.filter(discord_announcement_channel_id__gt="")

        ordering = params.get("ordering", "-scheduled_at")
        if ordering == "closest":
            qs = qs.annotate(distance=Abs(F("scheduled_at") - Now())).order_by(
                "distance"
            )
        elif ordering in (
            "scheduled_at",
            "-scheduled_at",
            "name",
            "-signup_count",
        ):
            qs = qs.order_by(ordering)

        return qs

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        cache_key = f"event_list:{request.get_full_path()}"

        @cached_as(Event, EventSignup, Organization, extra=cache_key, timeout=60 * 60)
        def get_data() -> ReturnList:
            queryset = self.filter_queryset(self.get_queryset()).nocache()
            serializer = self.get_serializer(queryset, many=True)
            return serializer.data

        # cacheops returns a fresh deserialization on every hit; safe to mutate in place.
        data = list(get_data())
        _attach_user_can_manage(data, request.user)
        return Response(data)

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        pk = kwargs.get("pk")
        cache_key = f"event_detail:{pk}"

        @cached_as(
            Event.objects.filter(pk=pk),
            EventRepeater,
            EventSignup,
            CustomUser,
            BaseUserProfile,
            DotaUserProfile,
            OrgUser,
            OrgUserGameMmr,
            Organization,
            keep_fresh=True,
            extra=cache_key,
            timeout=60 * 60,
        )
        def get_data() -> ReturnDict:
            instance = self.get_object()
            return self.get_serializer(instance).data

        data = dict(get_data())
        _attach_user_can_manage(data, request.user)
        data.update(
            standing.event_viewer_flags(data["id"], data["organization"], request.user)
        )
        return Response(data)

    def perform_create(self, serializer: EventSerializer) -> None:
        org = serializer.validated_data.get("organization")
        if not has_org_staff_access(self.request.user, org):
            raise PermissionDenied(
                "You do not have permission to create events for this organization."
            )
        event = serializer.save(created_by=self.request.user)
        create_tournament_for_event(event)
        ensure_discord_event(event)
        open_signups = self.request.query_params.get("open_signups") == "true"
        if initial_state_for_new_event(open_signups) == EventState.SIGNUPS_OPEN:
            try:
                event.transition_state(EventState.SIGNUPS_OPEN)
            except ValueError:
                pass  # Event already in a non-upcoming state
        invalidate_after_commit(event)

        notify_create_discord_event(event)

    def perform_update(self, serializer: EventSerializer) -> None:
        previous_password = serializer.instance.dota_lobby_password
        previous_draft_options = event_draft_option_values(serializer.instance)
        previous_allow_user_signups = serializer.instance.allow_user_signups
        previous_roll_call_enabled = serializer.instance.roll_call_enabled
        previous_values = _event_field_values(
            serializer.instance, serializer.validated_data
        )
        with transaction.atomic():
            event = serializer.save()
            event.refresh_from_db(
                from_queryset=Event.objects.nocache().select_for_update(),
                fields=_CONCURRENTLY_WRITTEN_EVENT_FIELDS,
            )
            changed_fields = frozenset(
                name
                for name, value in _event_field_values(event, previous_values).items()
                if value != previous_values[name]
            )
            if changed_fields:
                standing.on_event_changed(event, fields=changed_fields)
        invalidate_after_commit(event)
        if event.allow_user_signups != previous_allow_user_signups:
            transaction.on_commit(lambda: notify_signup_changed(event))
        if (
            event.roll_call_enabled != previous_roll_call_enabled
            and event.state == EventState.SIGNUPS_OPEN
        ):
            transaction.on_commit(lambda: sync_event_roster(event))
        if event.dota_lobby_password != previous_password:
            log_lobby_password_changed(event, "event_update")
        result = sync_tournament_from_event(
            event, changed_draft_option_fields(previous_draft_options, event)
        )
        self._cascade_warning = result.get("warning")

        # If Discord config is set but no announcement has been sent yet, send it now.
        # This handles the case where an admin edits an event to add Discord config.
        # Only send when signups are open — not for upcoming events.
        if (
            event.state == EventState.SIGNUPS_OPEN
            and event.discord_announcement
            and event.discord_announcement_channel_id
        ):
            try:
                discord_event = event.discord_event
                has_announcement = (
                    discord_event.signup_message
                    and discord_event.signup_message.has_posted
                )
            except DiscordEvent.DoesNotExist:
                has_announcement = False

            # Fall back to DiscordMessageLog for pre-migration events
            if not has_announcement:
                has_announcement = DiscordMessageLog.objects.filter(
                    source="event_announcement", source_id=event.pk, success=True
                ).exists()

            if not has_announcement:
                notify_create_discord_event(event)

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        response = super().update(request, *args, **kwargs)
        _attach_user_can_manage(response.data, request.user)
        if hasattr(self, "_cascade_warning") and self._cascade_warning:
            response.data["_warning"] = self._cascade_warning
        return response

    @action(
        detail=False,
        methods=["post"],
        url_path="discord-preview",
        permission_classes=[permissions.IsAuthenticated],
    )
    def discord_preview(self, request: Request) -> Response:
        """What a Discord post would contain for the given form values; sends nothing."""
        try:
            body = DiscordPreviewRequest.model_validate(request.data)
        except PydanticValidationError as exc:
            return Response(
                {
                    "error": "Invalid preview request.",
                    "detail": exc.errors(
                        include_url=False, include_context=False, include_input=False
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            preview = build_discord_preview(
                body.kind,
                body.context,
                body.values,
                request.user,
                open_signups=body.open_signups,
            )
        except ValidationError as exc:
            detail = exc.detail
            fields = detail if isinstance(detail, dict) else {"detail": detail}
            return Response(
                {"error": "Some preview values are invalid.", **fields},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except PreviewInputError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except DjangoPermissionDenied as exc:
            return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except Http404 as exc:
            return Response({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        return Response(preview.model_dump(mode="json"))

    def check_object_permissions(self, request: Request, obj: Event) -> None:
        super().check_object_permissions(request, obj)
        # Only enforce staff check for standard CRUD mutations (update/delete).
        # Custom actions (rsvp, open_signups, etc.) handle permissions internally.
        if self.action in ("update", "partial_update", "destroy"):
            if not has_org_staff_access(request.user, obj.organization):
                self.permission_denied(request)

    @action(
        detail=True,
        methods=["get"],
        url_path="lobby-password",
        permission_classes=[permissions.AllowAny],
    )
    def lobby_password(self, request: Request, pk: str | None = None) -> Response:
        """The event's lobby password, for org staff and registered players.

        Staff (who may edit the event) also get the mode and where the
        password comes from; registered players (events.services.
        is_registered_for_event) get the password only; anyone else a 404.
        Never cached: the answer depends on the user.
        """
        event = (
            Event.objects.nocache()
            .select_related("organization", "event_repeater")
            .filter(pk=_pk_or_none(pk))
            .first()
        )
        if event is None:
            return _no_lobby_password()
        if has_org_staff_access(request.user, event.organization):
            return Response(_staff_lobby_password(event))
        if is_registered_for_event(request.user, event):
            return Response({"password": event.dota_lobby_password})
        return _no_lobby_password()

    @action(
        detail=True,
        methods=["get"],
        url_path="signup-history",
        permission_classes=[permissions.AllowAny],
    )
    def signup_history(self, request: Request, pk: str | None = None) -> Response:
        """Staff-only signup ledger for the event, newest first (keyset paged)."""
        event = (
            Event.objects.nocache()
            .select_related("organization", "tournament_league")
            .filter(pk=_pk_or_none(pk))
            .first()
        )
        if event is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        if not has_event_staff_access(request.user, event):
            logger.info(
                "signup_history_denied",
                system="events",
                subsystem="ledger",
                event_id=event.pk,
                user_id=request.user.pk,
            )
            return Response(status=status.HTTP_403_FORBIDDEN)
        params, errors = _history_params(request.query_params)
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        size: int = params["page_size"]
        cursor: HistoryCursor | None = params["cursor"]
        qs = signup_history_queryset(
            event, user_id=params["user_id"], action=params["action"]
        )
        count = qs.count()
        if cursor is not None:
            qs = qs.filter(history_after_q(cursor))
        rows = list(qs[: size + 1])
        next_token = (
            HistoryCursor(rows[size - 1].occurred_at, rows[size - 1].pk).token
            if len(rows) > size
            else None
        )
        rows = rows[:size]
        user_ids = {
            uid
            for row in rows
            for uid in (row.subject_user_id, row.actor_user_id)
            if uid
        }
        serializer = SignupLedgerEntrySerializer(
            rows,
            many=True,
            context={
                "request": request,
                "_history_guild_nicknames": guild_nicknames(
                    event.organization_id, user_ids
                ),
            },
        )
        logger.info(
            "signup_history_viewed",
            system="events",
            subsystem="ledger",
            event_id=event.pk,
            user_id=request.user.pk,
            filter_user=params["user_id"],
            filter_action=params["action"],
            page_size=size,
            has_cursor=cursor is not None,
        )
        return Response(
            build_cursor_envelope(
                request, count=count, next_cursor=next_token, results=serializer.data
            )
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="lobby-password/regenerate",
        permission_classes=[permissions.IsAuthenticated],
    )
    def regenerate_lobby_password(
        self, request: Request, pk: str | None = None
    ) -> Response:
        """Generate a new random lobby password (org staff, random mode only).

        Lobbies that already exist keep their password.
        """
        event = (
            Event.objects.nocache()
            .select_related("organization", "tournament", "event_repeater")
            .filter(pk=_pk_or_none(pk))
            .first()
        )
        if event is None or not has_org_staff_access(request.user, event.organization):
            return _no_lobby_password()
        try:
            regenerate_event_lobby_password(event)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(_staff_lobby_password(event))

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated],
    )
    def signup(self, request: Request, pk: str | None = None) -> Response:
        """Single canonical signup endpoint accepting an intent + optional profile patch.

        Body: {"intent": "rsvp" | "tentative", "profile": {...}}
        """
        event = self.get_object()
        body = request.data or {}
        intent = body.get("intent")
        if not isinstance(intent, str) or intent not in _SIGNUP_INTENT_COMMITMENT:
            return _signup_refusal(
                event, request.user, intent, "intent must be 'rsvp' or 'tentative'"
            )

        try:
            patch = SignupInputPatch(**(body.get("profile") or {}))
        except PydanticValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            msg = first.get("msg") or str(exc)
            return _signup_refusal(event, request.user, intent, msg)

        try:
            precheck_friend_id(patch.steam_account_id, request.user)
        except DjangoValidationError as exc:
            return _signup_refusal(event, request.user, intent, exc.messages[0])

        try:
            with transaction.atomic():
                org_user = resolve_or_create_org_user(request.user, event.organization)
                apply_signup_input(org_user=org_user, event=event, patch=patch)
                if intent == "rsvp":
                    signup = process_rsvp(
                        event, request.user, actor=SignupActor.from_request(request)
                    )
                else:
                    signup = create_tentative_signup(
                        event, request.user, actor=SignupActor.from_request(request)
                    )
        except SignupRefused as exc:
            return _signup_refusal(event, request.user, intent, str(exc), exc.result)
        except DjangoValidationError as exc:
            msg = exc.messages[0] if hasattr(exc, "messages") else str(exc)
            return _signup_refusal(event, request.user, intent, msg)
        except ValueError as exc:
            return _signup_refusal(event, request.user, intent, str(exc))

        return Response(
            EventSignupSerializer(signup, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["get"],
        permission_classes=[permissions.IsAuthenticated],
    )
    def eligibility(self, request: Request, pk: str | None = None) -> Response:
        """GET /api/events/<pk>/eligibility/?intent=main|maybe for the request
        user. Never creates an OrgUser."""
        event = self.get_object()
        intent = request.query_params.get("intent", Commitment.MAIN)
        if intent not in Commitment.values:
            return Response(
                {"error": "intent must be 'main' or 'maybe'"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = evaluate_signup(event, request.user, intent=intent)
        return Response(
            {
                "admissible": result.admissible,
                "reasons": result.as_dicts(),
                "has_registered_steam_id": has_registered_steam_id(request.user),
            }
        )

    @action(detail=True, methods=["post"], url_path="admin-signup")
    def admin_signup(self, request: Request, pk: str | None = None) -> Response:
        """Admin adds a user to the event signup list.
        POST /api/events/<pk>/admin-signup/ {"user_id": <pk>, "reason"?: str}
        """
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        user_id = request.data.get("user_id")
        if not user_id:
            return Response(
                {"error": "user_id is required"}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            user = CustomUser.objects.get(pk=user_id)
        except CustomUser.DoesNotExist:
            return Response(
                {"error": "User not found"}, status=status.HTTP_404_NOT_FOUND
            )
        try:
            signup = staff_add_signup(
                event,
                user,
                actor=SignupActor.for_request_on(request, user, event, staff_only=True),
                reason=reason,
            )
            return Response(
                EventSignupSerializer(signup, context={"request": request}).data,
                status=status.HTTP_201_CREATED,
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def open_signups(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            event.transition_state(EventState.SIGNUPS_OPEN)
            qs = with_event_staff(with_signup_counts(Event.objects.filter(pk=event.pk)))
            data = EventSerializer(qs.first()).data
            _attach_user_can_manage(data, request.user)
            return Response(data)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def start_roll_call(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        if not has_event_operator_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            synced = enter_roll_call(
                event, actor=SignupActor.from_request(request, role=ActorRole.STAFF)
            )
            return Response(_roster_sync_payload(event, synced, request.user))
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def reopen_signups(self, request: Request, pk: str | None = None) -> Response:
        """Corrective transition from ROLL_CALL back to SIGNUPS_OPEN.

        Quiet: no Discord re-announcement; the signup post is edited in
        place. The roster is resynced to the signup-phase rule, so approved
        players come back when roll_call_enabled is off.
        """
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            with transaction.atomic():
                cancel_ready_check(
                    event,
                    actor=SignupActor.from_request(request, role=ActorRole.STAFF),
                    reason="reopened",
                )
                event.transition_state(EventState.SIGNUPS_OPEN)
                synced = sync_event_roster(event)
            return Response(_roster_sync_payload(event, synced, request.user))
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def start_tournament(self, request: Request, pk: str | None = None) -> Response:
        """Start the tournament (after roll call or directly).

        Self-heals events whose tournament is missing or has an empty roster.
        """
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            if event.state not in (EventState.ROLL_CALL, EventState.SIGNUPS_OPEN):
                return Response(
                    {"error": f"Cannot start tournament from '{event.state}' state."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            with transaction.atomic():
                held = event.state == EventState.ROLL_CALL and not close_for_start(
                    event,
                    actor=SignupActor.from_request(request, role=ActorRole.STAFF),
                )
                if not held:
                    ensure_tournament_with_signups(event)
                    event.transition_state(EventState.IN_PROGRESS)
                    finalize_event_tournament(event)
            if held:
                return Response(
                    {"code": "ready_check_held", "error": READY_CHECK_HELD_MESSAGE},
                    status=status.HTTP_409_CONFLICT,
                )
            qs = with_event_staff(with_signup_counts(Event.objects.filter(pk=event.pk)))
            data = EventSerializer(qs.first()).data
            _attach_user_can_manage(data, request.user)
            return Response(data)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    def _ready_check_operator_event(self, request: Request) -> Event:
        event = self.get_object()
        if not has_event_operator_access(request.user, event):
            raise PermissionDenied()
        return event

    @action(detail=True, methods=["get", "post"], url_path="voice-presence")
    def voice_presence(self, request: Request, pk: str | None = None) -> Response:
        event = self._ready_check_operator_event(request)
        fields = (
            "user_id",
            "present",
            "source",
            "first_joined_at",
            "last_joined_at",
            "last_left_at",
            "last_seen_at",
        )
        if request.method == "GET":
            guild_id = event.organization.discord_server_id or None
            channel_id = event.event_voice_channel_id
            return Response(
                {
                    "feed": {
                        "guild_id": guild_id,
                        "age_seconds": voice_feed_age_seconds(guild_id)
                        if guild_id
                        else None,
                        "channel_age_seconds": (
                            voice_feed_age_seconds(guild_id, channel_id)
                            if guild_id and channel_id
                            else None
                        ),
                    },
                    "voice_channel_id": channel_id,
                    "presences": list(
                        EventVoicePresence.objects.filter(event=event)
                        .order_by("user_id")
                        .values(*fields)
                    ),
                }
            )
        body = VoicePresenceOverrideInputSerializer(data=request.data)
        if not body.is_valid():
            return Response({"code": "invalid", "error": body.errors}, status=400)
        member = (
            CustomUser.objects.nocache()
            .filter(pk=body.validated_data["user_id"])
            .first()
        )
        if member is None:
            return Response({"error": "User not found."}, status=404)
        try:
            result = set_presence_manually(
                event,
                member,
                present=body.validated_data["present"],
                reason=body.validated_data["reason"],
                actor=SignupActor.from_request(request, role=ActorRole.STAFF),
            )
        except ValueError as exc:
            if str(exc) != "not_signed_up":
                raise
            return Response(
                {"code": "not_signed_up", "error": "User is not signed up."}, status=400
            )
        return Response(
            {
                "presence": {
                    field: getattr(result.presence, field) for field in fields
                },
                "ledger_entry_id": result.ledger_entry_id,
                "confirm": str(result.confirm) if result.confirm is not None else None,
            }
        )

    @action(detail=True, methods=["get"], url_path="ready-check")
    def ready_check(self, request: Request, pk: str | None = None) -> Response:
        event = self._ready_check_operator_event(request)
        return Response({"ready_check": _ready_check_data(_live_check_pk(event))})

    @action(detail=True, methods=["post"], url_path="ready-check/open")
    def ready_check_open(self, request: Request, pk: str | None = None) -> Response:
        event = self._ready_check_operator_event(request)
        try:
            with transaction.atomic():
                result = open_ready_check(
                    event,
                    actor=SignupActor.from_request(request, role=ActorRole.STAFF),
                )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "ready_check": _ready_check_data(result.check.pk),
                "created": result.created,
                "event": _event_payload(event.pk, request.user),
            }
        )

    @action(detail=True, methods=["post"], url_path="ready-check/escalate")
    def ready_check_escalate(self, request: Request, pk: str | None = None) -> Response:
        event = self._ready_check_operator_event(request)
        with transaction.atomic():
            locked = lock_event(event)
            check = live_ready_check(locked, lock=True)
            if check is None:
                return _ready_check_conflict("no_ready_check", NO_READY_CHECK_MESSAGE)
            before = (check.phase, check.escalated_at)
            escalate_ready_check(
                event, actor=SignupActor.from_request(request, role=ActorRole.STAFF)
            )
            check.refresh_from_db()
            changed = (check.phase, check.escalated_at) != before
        return Response(
            {"ready_check": _ready_check_data(check.pk), "changed": changed}
        )

    @action(detail=True, methods=["post"], url_path="ready-check/close")
    def ready_check_close(self, request: Request, pk: str | None = None) -> Response:
        event = self._ready_check_operator_event(request)
        with transaction.atomic():
            result = close_ready_check(
                event, actor=SignupActor.from_request(request, role=ActorRole.STAFF)
            )
        if result.check is None:
            return _ready_check_conflict("no_ready_check", NO_READY_CHECK_MESSAGE)
        return Response(
            {
                "ready_check": _ready_check_data(result.check.pk),
                "changed": result.changed,
                "dropped_user_ids": list(result.dropped_user_ids),
                "promoted_signup_ids": list(result.promoted_signup_ids),
            }
        )

    @action(detail=True, methods=["post"], url_path="ready-check/resolve")
    def ready_check_resolve(self, request: Request, pk: str | None = None) -> Response:
        event = self._ready_check_operator_event(request)
        body = ReadyCheckResolveInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                result = resolve_held_ready_check(
                    event,
                    actor=SignupActor.from_request(request, role=ActorRole.STAFF),
                    apply_drops=body.validated_data["apply_drops"],
                    keep_signup_ids=body.validated_data["keep_signup_ids"],
                    reason=body.validated_data["reason"],
                )
        except NotHeldError as e:
            return _ready_check_conflict("not_held", str(e))
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if result.check is None:
            return _ready_check_conflict("no_ready_check", NO_READY_CHECK_MESSAGE)
        return Response(
            {
                "ready_check": _ready_check_data(result.check.pk),
                "changed": result.changed,
                "dropped_user_ids": list(result.dropped_user_ids),
                "promoted_signup_ids": list(result.promoted_signup_ids),
            }
        )

    @action(detail=True, methods=["post"], url_path="ready-check/confirm")
    def ready_check_confirm(self, request: Request, pk: str | None = None) -> Response:
        event = self._ready_check_operator_event(request)
        body = ReadyCheckConfirmInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        reason = parse_staff_reason(request.data)
        member = (
            CustomUser.objects.nocache()
            .filter(pk=body.validated_data["user_id"])
            .first()
        )
        return _confirm_response(
            event,
            member,
            via=ReadyCheckConfirmVia.STAFF,
            actor=SignupActor.from_request(request, role=ActorRole.STAFF),
            not_in_check_message=MEMBER_NOT_IN_CHECK_MESSAGE,
            reason=reason,
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="ready",
        permission_classes=[permissions.IsAuthenticated],
    )
    def ready(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        return _confirm_response(
            event,
            request.user,
            via=ReadyCheckConfirmVia.WEB,
            actor=SignupActor.from_request(request, role=ActorRole.MEMBER),
            not_in_check_message=SELF_NOT_IN_CHECK_MESSAGE,
        )

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Delete an event; signup history needs an org admin's ?confirm=true."""
        event = self.get_object()
        confirm = request.query_params.get("confirm") == "true"
        if confirm and not has_org_admin_access(request.user, event.organization):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            teardown_event(event, actor=request.user, confirm_signup_records=confirm)
        except SignupRecordsConflict as conflict:
            return Response(
                {"error": "has_signup_records", "count": conflict.count},
                status=status.HTTP_409_CONFLICT,
            )
        except SignupRecordsPermissionError:
            return Response(status=status.HTTP_403_FORBIDDEN)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        serializer = CancelEventSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            cancel_event(
                event, actor=request.user, reason=serializer.validated_data["reason"]
            )
            qs = with_event_staff(with_signup_counts(Event.objects.filter(pk=event.pk)))
            data = EventSerializer(qs.first()).data
            _attach_user_can_manage(data, request.user)
            return Response(data)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def complete(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        _require_event_staff_manager(request.user, event)
        if event.state not in (EventState.ROLL_CALL, EventState.IN_PROGRESS):
            return Response(
                {"error": f"Cannot complete an event in '{event.state}' state."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = close_event(
            event, new_state=EventState.COMPLETED, source="admin", actor=request.user
        )
        if not result.closed:
            return Response(
                {"error": f"Cannot complete an event in '{result.state}' state."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(_event_payload(event.pk, request.user))

    @action(detail=True, methods=["put"], url_path="staff")
    def staff(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        _require_event_staff_manager(request.user, event)
        body = EventStaffInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        host_id: int | None = body.validated_data["host_id"]
        helper_ids: list[int] = body.validated_data["helper_ids"]
        org = event.organization
        with transaction.atomic():
            event = Event.objects.nocache().select_for_update().get(pk=event.pk)
            users = CustomUser.objects.nocache().in_bulk(
                [*helper_ids, *([host_id] if host_id is not None else [])]
            )
            for user in users.values():
                resolve_or_create_org_user(user, org)
            previous_host_id = event.host_id
            previous_helper_ids = sorted(
                event.helpers.nocache().values_list("pk", flat=True)
            )
            event.host_id = host_id
            event.save(update_fields=["host", "updated_at"])
            event.helpers.set(helper_ids)
            staff_result = standing.on_event_changed(
                event, fields=frozenset({"host", "helpers"})
            )
            OrgLog.objects.create(
                organization=org,
                actor=request.user,
                action="set_event_staff",
                details={
                    "event_id": event.pk,
                    "host_id": host_id,
                    "helper_ids": helper_ids,
                    "previous_host_id": previous_host_id,
                    "previous_helper_ids": previous_helper_ids,
                },
            )
            invalidate_after_commit(event)
        logger.info(
            "event_staff_set",
            system="events",
            subsystem="views",
            event_id=event.pk,
            org_id=org.pk,
            actor_id=request.user.pk,
            host_id=host_id,
            helper_count=len(helper_ids),
            **staff_result.log_fields(),
        )
        return Response(_event_payload(event.pk, request.user))

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="permission-checks",
        permission_classes=[permissions.IsAuthenticated],
    )
    def permission_checks(self, request: Request, pk: str | None = None) -> Response:
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response({"error": "Permission denied"}, status=403)
        if request.method == "POST":
            try:
                body = PermissionChecksRequest.model_validate(request.data)
            except PydanticValidationError as exc:
                return Response(
                    {
                        "error": "Invalid permission check request",
                        "detail": validation_error_details(exc),
                    },
                    status=400,
                )
            if any(
                check.action not in EVENT_ACTIONS & PUBLIC_PREVIEW_ACTIONS
                for check in body.checks
            ):
                return Response({"error": "Unsupported preview action"}, status=400)
            checks = preview_event_checks(event, body)
            refresh = body.refresh
        else:
            checks = saved_event_checks(event)
            refresh = request.query_params.get("refresh", "").lower() == "true"
        throttled = refresh and not DiscordPermissionRefreshThrottle().allow_request(
            request, self
        )
        result = permission_service.run_checks(
            event.organization.discord_server_id or None,
            checks,
            refresh=refresh and not throttled,
        )
        if throttled:
            for check in result.checks:
                check.refresh_state = "throttled"
        return Response(result.model_dump(mode="json"))

    @action(detail=True, methods=["get"])
    def discord(self, request: Request, pk: str | None = None) -> Response:
        """Get Discord state for this event.
        GET /api/events/<pk>/discord/
        """
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)

        try:
            discord_event = event.discord_event
        except DiscordEvent.DoesNotExist:
            return Response({"detail": "No Discord state for this event"}, status=404)

        @cached_as(
            DiscordEvent,
            DiscordEventMsgSignup,
            DiscordEventMsgAnnouncement,
            DiscordEventLog,
            DiscordEventDM,
            DiscordMessageLog,
            CustomUser,
            BaseUserProfile,
            DotaUserProfile,
            OrgUser,
            OrgUserGameMmr,
            Organization,
            extra=f"discord_state:{pk}",
            timeout=60,
        )
        def get_data() -> ReturnDict:
            return DiscordEventDetailSerializer(discord_event).data

        return Response(get_data())

    @action(detail=True, methods=["post"])
    def restart_tournament(self, request: Request, pk: str | None = None) -> Response:
        """Delete current tournament, create fresh one, reopen signups."""
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            restart_event_tournament(
                event,
                actor=request.user,
                can_reopen=has_org_admin_access(request.user, event.organization),
            )
            event.refresh_from_db()
            qs = with_event_staff(with_signup_counts(Event.objects.filter(pk=event.pk)))
            data = EventSerializer(qs.first()).data
            _attach_user_can_manage(data, request.user)
            return Response(data)
        except ReopenNotPermitted as e:
            return Response({"error": str(e)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class EventSignupViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = EventSignupSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self) -> QuerySet[EventSignup]:
        return signup_list_queryset(
            self.request.query_params.get("event"), for_list=self.action == "list"
        )

    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        signup = self.get_object()
        if not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)

        mmr_override = None
        game_type = game_for_event(signup.event)
        if request.data:
            raw_mmr = request.data.get("mmr")
            if raw_mmr is not None:
                try:
                    mmr_override = int(raw_mmr)
                except (TypeError, ValueError):
                    return Response(
                        {"error": "mmr must be an integer."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                try:
                    validate_org_mmr(game_type, mmr_override)
                except OrgMmrError as e:
                    return Response(
                        {"error": str(e)}, status=status.HTTP_400_BAD_REQUEST
                    )

        try:
            with transaction.atomic():
                result = approve_signup(
                    signup,
                    mmr_override=mmr_override,
                    actor=SignupActor.for_request_on(
                        request, signup.user, signup.event, staff_only=True
                    ),
                    reason=reason,
                )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            EventSignupSerializer(result, context={"request": request}).data
        )

    @action(detail=True, methods=["post"])
    def recheck(self, request: Request, pk: str | None = None) -> Response:
        signup = self.get_object()
        if not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        with transaction.atomic():
            recheck_signup(signup)
        return Response(
            EventSignupSerializer(signup, context={"request": request}).data
        )

    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        signup = self.get_object()
        if not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        try:
            return Response(
                EventSignupSerializer(
                    reject_signup(
                        signup,
                        actor=SignupActor.for_request_on(
                            request, signup.user, signup.event, staff_only=True
                        ),
                        reason=reason,
                    ),
                    context={"request": request},
                ).data
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk: str | None = None) -> Response:
        signup = self.get_object()
        if not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        try:
            confirmed = staff_confirm_signup(
                signup,
                actor=SignupActor.for_request_on(
                    request, signup.user, signup.event, staff_only=True
                ),
                reason=reason,
            )
            return Response(
                EventSignupSerializer(confirmed, context={"request": request}).data
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def cancel_signup(self, request: Request, pk: str | None = None) -> Response:
        signup = self.get_object()
        is_staff_action = signup.user_id != request.user.pk
        if is_staff_action and not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        actor = SignupActor.for_request_on(request, signup.user, signup.event)
        try:
            return Response(
                EventSignupSerializer(
                    cancel_signup(signup, actor=actor, reason=reason),
                    context={"request": request},
                ).data
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def unconfirm(self, request: Request, pk: str | None = None) -> Response:
        """Revert a confirmed signup back to approved."""
        signup = self.get_object()
        if not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        try:
            return Response(
                EventSignupSerializer(
                    unconfirm_signup(
                        signup,
                        actor=SignupActor.for_request_on(
                            request, signup.user, signup.event, staff_only=True
                        ),
                        reason=reason,
                    ),
                    context={"request": request},
                ).data
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def demote(self, request: Request, pk: str | None = None) -> Response:
        """Move an active signup to the end of the waitlist."""
        signup = self.get_object()
        if not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        try:
            return Response(
                EventSignupSerializer(
                    demote_to_waitlist(
                        signup,
                        actor=SignupActor.for_request_on(
                            request, signup.user, signup.event, staff_only=True
                        ),
                        reason=reason,
                    ),
                    context={"request": request},
                ).data
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def reinstate(self, request: Request, pk: str | None = None) -> Response:
        """Reinstate a removed signup.

        Staff may always reinstate; the owner only when self-serve is open.
        """
        signup = self.get_object()
        is_staff = has_event_staff_access(request.user, signup.event)
        if signup.user != request.user and not is_staff:
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        try:
            if not is_staff:
                ensure_self_serve(signup.event, request.user)
            return Response(
                EventSignupSerializer(
                    reinstate_signup(
                        signup,
                        actor=SignupActor.for_request_on(
                            request, signup.user, signup.event, staff_only=is_staff
                        ),
                        for_staff_placement=is_staff,
                        reason=reason,
                    ),
                    context={"request": request},
                ).data
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"], url_path="void-withdrawal")
    def void_withdrawal(self, request: Request, pk: str | None = None) -> Response:
        signup = self.get_object()
        if not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        override = parse_override_request(request.data)
        reason = parse_staff_reason(request.data)
        try:
            restored = void_withdrawal_service(
                signup,
                actor=SignupActor.for_request_on(
                    request, signup.user, signup.event, staff_only=True
                ),
                reason=reason,
                acknowledged_codes=override.acknowledged_codes,
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            EventSignupSerializer(restored, context={"request": request}).data
        )

    @action(detail=True, methods=["post"], url_path="transfer")
    def transfer(self, request: Request, pk: str | None = None) -> Response:
        signup = self.get_object()
        if not request.user.is_authenticated:
            return Response(status=status.HTTP_403_FORBIDDEN)
        is_owner = signup.user_id == request.user.pk
        if not is_owner and not has_event_staff_access(request.user, signup.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        reason = parse_staff_reason(request.data)
        acknowledged = (
            [] if is_owner else parse_override_request(request.data).acknowledged_codes
        )
        recipient = _transfer_recipient(request.data)
        if recipient is None:
            return _transfer_refusal_response(
                SpotTransferRefused(
                    "recipient_not_found",
                    TRANSFER_REFUSAL_MESSAGES["recipient_not_found"],
                )
            )
        try:
            result = transfer_spot(
                signup,
                recipient,
                actor=SignupActor.for_request_on(
                    request, signup.user, signup.event, staff_only=not is_owner
                ),
                reason=reason,
                acknowledged=acknowledged,
            )
        except SpotTransferRefused as e:
            return _transfer_refusal_response(e)
        context = {"request": request}
        return Response(
            {
                "mode": result.mode,
                "correlation_id": result.correlation_id,
                "giver": EventSignupSerializer(result.giver, context=context).data,
                "recipient": EventSignupSerializer(
                    result.recipient, context=context
                ).data,
            }
        )


def _transfer_recipient(data: Any) -> CustomUser | None:
    serializer = SpotTransferRequestSerializer(data=data)
    if not serializer.is_valid():
        return None
    return (
        CustomUser.objects.nocache()
        .filter(pk=serializer.validated_data["recipient_user_id"])
        .first()
    )


def _transfer_refusal_response(exc: SpotTransferRefused) -> Response:
    body: dict[str, object] = {"code": exc.code, "error": exc.message}
    if exc.reasons:
        body["reasons"] = list(exc.reasons)
    return Response(body, status=status.HTTP_400_BAD_REQUEST)


class EventTeamViewSet(viewsets.ModelViewSet):
    serializer_class = EventTeamSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def check_object_permissions(self, request: Request, obj: EventTeam) -> None:
        super().check_object_permissions(request, obj)
        if self.action in ("update", "partial_update", "destroy"):
            if not has_org_staff_access(request.user, obj.event.organization):
                self.permission_denied(request)

    def get_queryset(self) -> QuerySet[EventTeam]:
        qs = (
            EventTeam.objects.select_related("event", "captain")
            .prefetch_related("captain__base_profile")
            .annotate(member_count=Count("members"))
        )
        event_id = self.request.query_params.get("event")
        if event_id:
            qs = qs.filter(event_id=event_id)
        return qs

    def perform_create(self, serializer: EventTeamSerializer) -> None:
        event = serializer.validated_data.get("event")
        if not has_org_staff_access(self.request.user, event.organization):
            raise PermissionDenied(
                "You do not have permission to create teams for this event."
            )
        serializer.save()


class OrgEventDefaultsViewSet(viewsets.GenericViewSet):
    """Get or update event defaults for an organization.

    GET   /events/defaults/?organization=<pk>  — returns defaults (auto-creates if missing)
    PATCH /events/defaults/<pk>/               — update defaults (org admins only)
    """

    serializer_class = OrgEventDefaultsSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self) -> QuerySet[OrgEventDefaults]:
        return OrgEventDefaults.objects.select_related("organization")

    def list(self, request: Request) -> Response:
        org_id = request.query_params.get("organization")
        if not org_id:
            return Response(
                {"error": "organization param required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            org = Organization.objects.get(pk=int(org_id))
        except Organization.DoesNotExist:
            return Response(
                {"error": "Organization not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        defaults, _ = OrgEventDefaults.objects.get_or_create(organization=org)
        return Response(OrgEventDefaultsSerializer(defaults).data)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        defaults = self.get_object()
        if not has_org_admin_access(request.user, defaults.organization):
            raise PermissionDenied("Org admin access required.")
        serializer = self.get_serializer(defaults, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        invalidate_obj(defaults)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Task Schedule — per-event projected timeline
# ---------------------------------------------------------------------------


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def get_event_task_schedule(request: Request, event_id: int) -> Response:
    """Return projected task timeline for an event.

    Calculates when each notification/task will fire based on the event's
    Discord config, scheduled_at, and signups_open_at times. Checks
    DiscordMessageLog and DiscordEventLog to determine fired status.
    """

    try:
        event = Event.objects.select_related(
            "organization", "event_repeater", "tournament", "tournament_league"
        ).get(pk=event_id)
    except Event.DoesNotExist:
        return Response({"error": "Event not found"}, status=status.HTTP_404_NOT_FOUND)
    if not has_event_staff_access(request.user, event):
        return Response(status=status.HTTP_403_FORBIDDEN)

    now = tz.now()

    fired_sources = set(
        DiscordMessageLog.objects.filter(
            source_id=event.pk,
            success=True,
        ).values_list("source", flat=True)
    )

    fired_actions = set()
    try:
        discord_event = event.discord_event
        fired_actions = set(
            DiscordEventLog.objects.filter(
                discord_event=discord_event,
                success=True,
            ).values_list("action", flat=True)
        )
    except Exception:
        pass

    has_dms = False
    try:
        has_dms = DiscordEventDM.objects.filter(
            discord_event__event=event,
            dm_type=DMType.SIGNUP_REMINDER,
        ).exists()
    except Exception:
        pass

    last_fired_map = {}
    for row in (
        DiscordMessageLog.objects.filter(source_id=event.pk, success=True)
        .select_related("fired_by")
        .order_by("-created_at")
    ):
        if row.source not in last_fired_map:
            fired_by_data = None
            if row.fired_by:
                fired_by_data = {
                    "pk": row.fired_by.pk,
                    "username": row.fired_by.username,
                    "nickname": row.fired_by.nickname,
                    "discordNickname": row.fired_by.discordNickname,
                    "discordId": row.fired_by.discordId,
                    "avatar": row.fired_by.avatar,
                }
            last_fired_map[row.source] = {
                "created_at": row.created_at,
                "fired_by": fired_by_data,
            }

    def _task(
        task: str,
        label: str,
        enabled: bool,
        fires_at: datetime | None = None,
        log_source: str | None = None,
        misconfigured: bool = False,
        check_interval: str | None = None,
        description: str = "",
    ) -> dict[str, Any]:
        """Build a task entry with status and timing details."""
        entry = {
            "task": task,
            "label": label,
            "fires_at": fires_at.isoformat() if fires_at else None,
            "description": description,
            "check_interval": check_interval,
            "last_fired_at": None,
            "fired_by": None,
            "can_fire": False,
        }

        if misconfigured:
            entry["status"] = "misconfigured"
            entry["description"] = (
                description or "Enabled but missing channel/server config"
            )
            return entry
        if not enabled:
            entry["status"] = "disabled"
            return entry

        if task == "signup_reminder":
            s = (
                "fired"
                if has_dms
                else ("pending" if fires_at and now < fires_at else "ready")
            )
        elif log_source and log_source in fired_sources:
            s = "fired"
        elif task == "scheduled_event" and "create_scheduled_event" in fired_actions:
            s = "fired"
        elif task == "signup_post" and "send_signup_post" in fired_actions:
            s = "fired"
        elif task == "announcement" and "event_announcement" in fired_sources:
            s = "fired"
        elif fires_at and now < fires_at:
            s = "pending"
        else:
            s = "ready"

        # Discord rejects scheduled events that start in the past, and both the
        # sync and the task skip them, so an unfired one can never fire now.
        if (
            task == "scheduled_event"
            and s == "ready"
            and not starts_in_future(event.scheduled_at, now)
        ):
            s = "disabled"
            entry["description"] = "Start time has passed; Discord rejects past starts"

        entry["status"] = s
        # signup_post + announcement support re-firing as "Repost" when the
        # Discord post is missing (deleted externally) or to push a fresh
        # version. fire_event_task clears dedup state before re-running.
        repostable = task in ("signup_post", "announcement")
        entry["can_fire"] = s in ("ready", "pending") or (s == "fired" and repostable)
        if log_source and log_source in last_fired_map:
            info = last_fired_map[log_source]
            entry["last_fired_at"] = info["created_at"].isoformat()
            entry["fired_by"] = info["fired_by"]

        return entry

    has_channel = bool(event.discord_announcement_channel_id)
    attendance_channel: str = attendance_reminder_channel(event)
    profile_channel: str = profile_reminder_channel(event)
    attendance_misconfigured: bool = (
        event.discord_confirm_attendance and not attendance_channel
    )
    profile_misconfigured: bool = event.discord_profile_reminder and not profile_channel
    no_post_channel: str = (
        "Enabled but no channel is set: pick one or set an announcement channel"
    )
    # Mirrored in frontend/app/components/events/startMentionPrerequisite.ts
    has_signup_post = (event.discord_announcement and has_channel) or (
        event.discord_post_signups and bool(event.discord_post_signups_channel_id)
    )

    tasks = [
        _task(
            "announcement",
            "Discord Announcement",
            enabled=event.discord_announcement and has_channel,
            log_source="event_announcement",
            misconfigured=event.discord_announcement and not has_channel,
            check_interval="On signups open",
            description="Posts signup embed + buttons when signups open",
        ),
        _task(
            "signup_post",
            "Signup Post",
            enabled=event.discord_post_signups
            and bool(event.discord_post_signups_channel_id),
            misconfigured=event.discord_post_signups
            and not event.discord_post_signups_channel_id,
            check_interval="On signups open",
            description="Creates forum thread or message for signups",
        ),
        _task(
            "scheduled_event",
            "Discord Scheduled Event",
            enabled=event.discord_create_event
            and bool(event.organization.discord_server_id),
            misconfigured=event.discord_create_event
            and not event.organization.discord_server_id,
            check_interval="Every 60s (sync)",
            description="Creates a Discord guild scheduled event",
        ),
        _task(
            "signup_reminder",
            "Signup Reminder",
            enabled=event.discord_signup_reminder
            and event.event_repeater_id is not None,
            fires_at=(
                event.scheduled_at
                - timedelta(hours=event.discord_signup_reminder_hours)
                if event.discord_signup_reminder
                else None
            ),
            log_source="signup_reminder",
            check_interval="Every 30s",
            misconfigured=event.discord_signup_reminder
            and event.event_repeater_id is None,
            description=(
                "DMs series subscribers who haven't signed up, "
                f"{event.discord_signup_reminder_hours}h before event"
            ),
        ),
        _task(
            "confirm_attendance",
            "Attendance Reminder",
            enabled=event.discord_confirm_attendance and bool(attendance_channel),
            fires_at=(
                event.scheduled_at
                - timedelta(hours=event.discord_confirm_attendance_hours)
                if event.discord_confirm_attendance
                else None
            ),
            log_source="attendance_reminder",
            check_interval="Every 30s",
            misconfigured=attendance_misconfigured,
            description=(
                no_post_channel
                if attendance_misconfigured
                else f"Posts {event.discord_confirm_attendance_hours}h before event "
                "in its own channel, or the announcement channel when none is set"
            ),
        ),
        _task(
            "profile_reminder",
            "Profile Reminder",
            enabled=event.discord_profile_reminder and bool(profile_channel),
            fires_at=(
                event.scheduled_at
                - timedelta(hours=event.discord_profile_reminder_hours)
                if event.discord_profile_reminder
                else None
            ),
            log_source="profile_reminder",
            check_interval="Every 30s",
            misconfigured=profile_misconfigured,
            description=(
                no_post_channel
                if profile_misconfigured
                else f"Posts {event.discord_profile_reminder_hours}h before event "
                "in its own channel, or the announcement channel when none is set"
            ),
        ),
        _task(
            "start_mention",
            "Start Mention",
            enabled=event.discord_start_mention and has_signup_post,
            fires_at=(
                event.scheduled_at
                - timedelta(minutes=event.discord_start_mention_minutes)
                if event.discord_start_mention
                else None
            ),
            log_source="start_mention",
            check_interval="Every 30s",
            misconfigured=event.discord_start_mention and not has_signup_post,
            description=(
                START_MENTION_NO_SIGNUP_POST_DESCRIPTION
                if event.discord_start_mention and not has_signup_post
                else (
                    f"Mentions signed-up members on the signup post "
                    f"{event.discord_start_mention_minutes}m before event"
                )
            ),
        ),
        _task(
            "signup_update",
            "Signup Update",
            enabled=has_signup_post,
            log_source=None,
            check_interval="On signup change",
            description="Edits announcement embed with updated signup counts",
        ),
        _task(
            "open_signups",
            "Auto-Open Signups",
            enabled=bool(getattr(event, "signups_open_at", None)),
            fires_at=(
                event.signups_open_at
                if hasattr(event, "signups_open_at") and event.signups_open_at
                else None
            ),
            check_interval="Every 60s",
            description="Transitions event from upcoming to signups_open",
        ),
        _task(
            "draft_dm",
            "Team Draft DM",
            enabled=event.discord_send_draft_link and event.tournament_id is not None,
            log_source="draft_link",
            check_interval="On draft start",
            description="DMs participants the team draft link",
        ),
        _task(
            "herodraft_dm",
            "Hero Draft DM",
            enabled=event.discord_send_herodraft_link
            and event.tournament_id is not None,
            check_interval="On hero draft start",
            description="DMs participants the hero draft link",
        ),
    ]

    return Response(tasks)


FIREABLE_TASKS = {
    "announcement": "events.tasks.send_event_announcement",
    "signup_post": "events.tasks.send_event_announcement",
    "scheduled_event": "events.tasks.create_discord_scheduled_event",
    "signup_reminder": "events.tasks.send_subscriber_notifications",
    "confirm_attendance": "events.tasks.fire_event_reminder",
    "profile_reminder": "events.tasks.fire_event_reminder",
    "signup_update": "events.tasks.send_signup_update",
    "start_mention": "events.tasks.send_start_mention",
    "open_signups": "events.tasks.open_scheduled_signups",
    "draft_dm": "events.tournament_tasks.send_tournament_draft_links",
    "herodraft_dm": "events.tournament_tasks.send_tournament_herodraft_links",
}

# Map fire task names to their message log source for idempotency
TASK_LOG_SOURCES = {
    "announcement": "event_announcement",
    "confirm_attendance": "attendance_reminder",
    "profile_reminder": "profile_reminder",
    "start_mention": "start_mention",
}


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def fire_event_task(request: Request, event_id: int, task_name: str) -> Response:
    """Manually fire a scheduled task for an event. Requires event staff access."""
    try:
        event = Event.objects.select_related("organization", "tournament_league").get(
            pk=event_id
        )
    except Event.DoesNotExist:
        return Response({"error": "Event not found"}, status=status.HTTP_404_NOT_FOUND)

    if not has_event_staff_access(request.user, event):
        return Response(
            {"error": "Staff access required"}, status=status.HTTP_403_FORBIDDEN
        )

    if task_name not in FIREABLE_TASKS:
        return Response(
            {"error": f"Unknown task: {task_name}"}, status=status.HTTP_400_BAD_REQUEST
        )

    if task_name == "scheduled_event" and not starts_in_future(event.scheduled_at):
        return Response(
            {"error": "Event start time has passed"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Idempotency: prevent double-fire for one-shot tasks (DMs). Repostable
    # tasks (signup_post, announcement) start a fresh delivery generation.
    REPOSTABLE = {"signup_post", "announcement"}
    if task_name == "signup_reminder":
        if DiscordEventDM.objects.filter(
            discord_event__event_id=event_id,
            dm_type=DMType.SIGNUP_REMINDER,
        ).exists():
            return Response(
                {"error": "Signup reminder DMs have already been sent for this event"},
                status=status.HTTP_409_CONFLICT,
            )
    elif task_name not in REPOSTABLE:
        log_source = TASK_LOG_SOURCES.get(task_name)
        if log_source:
            if DiscordMessageLog.objects.filter(
                source=log_source, source_id=event_id, success=True
            ).exists():
                return Response(
                    {"error": f"{task_name} has already been fired for this event"},
                    status=status.HTTP_409_CONFLICT,
                )

    celery_task = FIREABLE_TASKS[task_name]

    if task_name in REPOSTABLE:
        outcome, generation = reset_signup_delivery(event_id)
        if outcome == ResetOutcome.ACTIVE:
            return Response(
                {
                    "error": "A signup post attempt is already in progress. "
                    "Try again after it finishes."
                },
                status=status.HTTP_409_CONFLICT,
            )
        try:
            current_app.send_task(
                celery_task,
                args=[event_id],
                kwargs={
                    "generation": generation,
                    "manual": True,
                    "fired_by_user_id": request.user.pk,
                },
            )
        except Exception as exc:
            logger.warning(
                "signup_post_enqueue_failed",
                system="events",
                subsystem="views",
                task_name=task_name,
                event_id=event_id,
                generation=generation,
                error_type=type(exc).__name__,
            )
            return Response(
                {
                    "error": "Could not queue the signup post. Automatic posting will retry."
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        logger.info(
            "task_manually_fired",
            system="events",
            subsystem="views",
            task_name=task_name,
            event_id=event_id,
            user_id=request.user.pk,
            generation=generation,
        )
        return Response({"fired": task_name, "event_id": event_id})

    # Signup reminder → send_subscriber_notifications (DMs, takes event_id only)
    if task_name == "signup_reminder":
        current_app.send_task(celery_task, args=[event_id])
    elif task_name == "start_mention":
        current_app.send_task(
            celery_task,
            args=[event_id],
            kwargs={"fired_by_user_id": request.user.pk},
        )
    # Channel-post reminders: fire per-event with reminder_type and fired_by
    elif task_name in ("confirm_attendance", "profile_reminder"):
        current_app.send_task(
            celery_task,
            args=[event_id, task_name],
            kwargs={"fired_by_user_id": request.user.pk},
        )
    elif task_name == "draft_dm":
        if not event.tournament_id:
            return Response(
                {"error": "No tournament linked"}, status=status.HTTP_400_BAD_REQUEST
            )
        draft = Draft.objects.filter(tournament=event.tournament).first()
        if not draft:
            return Response(
                {"error": "No draft found for this tournament"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        current_app.send_task(celery_task, args=[event.tournament_id, draft.pk])
    elif task_name == "herodraft_dm":
        if not event.tournament_id:
            return Response(
                {"error": "No tournament linked"}, status=status.HTTP_400_BAD_REQUEST
            )
        game = Game.objects.filter(tournament=event.tournament).order_by("-pk").first()
        if not game:
            return Response(
                {"error": "No games found"}, status=status.HTTP_400_BAD_REQUEST
            )
        herodraft = HeroDraft.objects.filter(game=game).first()
        if not herodraft:
            return Response(
                {"error": "No hero draft found"}, status=status.HTTP_400_BAD_REQUEST
            )
        current_app.send_task(
            celery_task,
            args=[
                event.tournament_id,
                herodraft.pk,
                game.pk,
                game.radiant_team.name if game.radiant_team else "Radiant",
                game.dire_team.name if game.dire_team else "Dire",
            ],
        )
    elif task_name in ("scheduled_event", "signup_update"):
        current_app.send_task(celery_task, args=[event_id])
    else:
        current_app.send_task(celery_task)

    logger.info(
        "task_manually_fired",
        system="events",
        subsystem="views",
        task_name=task_name,
        event_id=event_id,
        user_id=request.user.pk,
    )
    return Response({"fired": task_name, "event_id": event_id})
