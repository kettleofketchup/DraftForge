"""Signup REST endpoints: the signup viewset and the signup actions on events."""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import QuerySet
from django.http import QueryDict
from pydantic import ValidationError as PydanticValidationError
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from events.constants import Commitment, SignupAction
from events.discord.state import signup_list_queryset
from events.eligibility import (
    FriendIdCheck,
    friend_id_error_status,
    has_registered_steam_id,
    recheck_signup,
    unconfirmed_notice,
)
from events.eligibility.membership import membership_facts
from events.eligibility_contract.reasons import ReasonCode
from events.exceptions import SpotTransferRefused
from events.models import Event, EventRosterSeat, EventSignup
from events.permissions import has_event_staff_access
from events.ready_check import staff_confirm_signup
from events.rosters.schemas import PlaceSignupIn, template_error_messages
from events.rosters.staff import (
    PlacementFacts,
    PlacementTarget,
    seat_role_ids,
    staff_place,
)
from events.schemas import SignupInputPatch, StaffFriendIdIn
from events.signups.admission import (
    SignupRefused,
    check_friend_id,
    decide_on_behalf,
    decide_signup,
)
from events.signups.friend_id import staff_set_friend_id
from events.signups.history import (
    HISTORY_MAX_PAGE_SIZE,
    HISTORY_PAGE_SIZE,
    MAX_DB_INT,
    HistoryCursor,
    decode_history_cursor,
    history_after_q,
    signup_history_queryset,
)
from events.signups.input import apply_signup_input
from events.signups.ledger import SignupActor
from events.signups.lifecycle import (
    approve_signup,
    cancel_signup,
    create_tentative_signup,
    process_rsvp,
    reject_signup,
    staff_add_signup,
    unconfirm_signup,
)
from events.signups.overrides import parse_override_request, parse_staff_reason
from events.signups.reinstate import reinstate_signup
from events.signups.serializers import (
    EventSignupSerializer,
    SignupLedgerEntrySerializer,
    SpotTransferRequestSerializer,
)
from events.signups.transfer import TRANSFER_REFUSAL_MESSAGES, transfer_spot
from events.signups.void import void_withdrawal as void_withdrawal_service
from events.signups.waitlist import demote_to_waitlist
from events.utils import _pk_or_none
from org.display_names import guild_nicknames
from org.membership import resolve_or_create_org_user
from org.mmr import OrgMmrError, game_for_event, validate_org_mmr
from telemetry.logging import get_logger
from tournament.listing import build_cursor_envelope
from user.steam_accounts import (
    steam_account_id_conflict_payload,
    steam_account_id_holder,
)

logger = get_logger(__name__)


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


_SIGNUP_INTENT_COMMITMENT: dict[str, Commitment] = {
    "rsvp": Commitment.MAIN,
    "tentative": Commitment.MAYBE,
}


def _signup_error(
    error: str,
    *,
    code: str | None = None,
    field: str | None = None,
    http_status: int = status.HTTP_400_BAD_REQUEST,
) -> Response:
    body: dict[str, Any] = {"error": error, "reasons": []}
    if code is not None:
        body["code"] = code
    if field is not None:
        body["field"] = field
    return Response(body, status=http_status)


def _signup_refusal(exc: SignupRefused) -> Response:
    body: dict[str, Any] = {"error": str(exc), "reasons": exc.result.as_dicts()}
    if exc.result.codes == [ReasonCode.STEAM_ACCOUNT_NOT_FOUND]:
        body["code"] = ReasonCode.STEAM_ACCOUNT_NOT_FOUND.value
        body["field"] = "steam_account_id"
    return Response(body, status=status.HTTP_400_BAD_REQUEST)


def _on_behalf_target(
    request: Request, raw: object
) -> tuple[CustomUser | None, Response | None]:
    """The member named by ``on_behalf_of``; None when signing up oneself."""
    if raw is None or raw == "":
        return None, None
    try:
        pk = int(str(raw))
    except ValueError:
        return None, _signup_error("on_behalf_of must be a user id")
    if pk == request.user.pk:
        return None, None
    target = CustomUser.objects.nocache().filter(pk=pk).first()
    if target is None:
        return None, _signup_error(
            "User not found", http_status=status.HTTP_404_NOT_FOUND
        )
    return target, None


def _user_steam(user: CustomUser) -> dict[str, Any]:
    return {
        "steam_account_id": user.steam_account_id,
        "steam_account_exists_checked": user.steam_account_exists_checked,
        "steam_account_not_found": user.steam_account_not_found,
    }


class EventSignupActionsMixin:
    """Signup actions served under an event: /api/events/<pk>/<action>/."""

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
        permission_classes=[permissions.IsAuthenticated],
    )
    def signup(self, request: Request, pk: str | None = None) -> Response:
        """Single canonical signup endpoint accepting an intent + optional profile patch.

        Body: {"intent": "rsvp" | "tentative", "profile": {...},
        "on_behalf_of"?: <user pk>}. On behalf of another member only
        "rsvp" is accepted and the profile patch is ignored.
        """
        event = self.get_object()
        body = request.data or {}
        intent = body.get("intent")
        if not isinstance(intent, str) or intent not in _SIGNUP_INTENT_COMMITMENT:
            return _signup_error("intent must be 'rsvp' or 'tentative'")
        target, error = _on_behalf_target(request, body.get("on_behalf_of"))
        if error is not None:
            return error
        if target is not None:
            return self._signup_on_behalf(request, event, target, intent)

        try:
            patch = SignupInputPatch(**(body.get("profile") or {}))
        except PydanticValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            msg = first.get("msg") or str(exc)
            return _signup_error(msg)

        actor = SignupActor.from_request(request)
        membership = membership_facts(event, request.user)
        try:
            check = check_friend_id(
                event,
                request.user,
                patch.steam_account_id,
                intent=_SIGNUP_INTENT_COMMITMENT[intent],
                actor=actor,
                membership=membership,
            )
        except SignupRefused as exc:
            return _signup_refusal(exc)
        except DjangoValidationError as exc:
            code = getattr(exc, "code", None)
            return _signup_error(
                exc.messages[0],
                code=code,
                field="steam_account_id",
                http_status=friend_id_error_status(code),
            )

        try:
            with transaction.atomic():
                org_user = resolve_or_create_org_user(request.user, event.organization)
                apply_signup_input(org_user=org_user, event=event, patch=patch)
                if intent == "rsvp":
                    signup = process_rsvp(
                        event, request.user, actor=actor, membership=membership
                    )
                else:
                    signup = create_tentative_signup(
                        event, request.user, actor=actor, membership=membership
                    )
        except SignupRefused as exc:
            return _signup_refusal(exc)
        except DjangoValidationError as exc:
            msg = exc.messages[0] if hasattr(exc, "messages") else str(exc)
            return _signup_error(msg)
        except ValueError as exc:
            return _signup_error(str(exc))

        user = CustomUser.objects.nocache().get(pk=request.user.pk)
        notice = (
            unconfirmed_notice(user)
            if check is FriendIdCheck.UNCONFIRMED and user.steam_account_unconfirmed
            else None
        )
        return Response(
            {
                **EventSignupSerializer(signup, context={"request": request}).data,
                "friend_id_notice": notice,
                "user_steam": _user_steam(user),
            },
            status=status.HTTP_201_CREATED,
        )

    def _signup_on_behalf(
        self, request: Request, event: Event, target: CustomUser, intent: str
    ) -> Response:
        if intent != "rsvp":
            return _signup_error("Only a full signup can be made for another member")
        actor = SignupActor.from_request(request)
        actor_membership = membership_facts(event, request.user)
        membership = membership_facts(event, target)
        try:
            with transaction.atomic():
                signup = process_rsvp(
                    event,
                    target,
                    actor=actor,
                    membership=membership,
                    actor_membership=actor_membership,
                )
        except SignupRefused as exc:
            return _signup_refusal(exc)
        except ValueError as exc:
            return _signup_error(str(exc))
        logger.info(
            "signup_on_behalf_created",
            system="events",
            subsystem="signup",
            event_id=event.pk,
            actor_id=request.user.pk,
            user_id=target.pk,
            signup_id=signup.pk,
            status=signup.status,
        )
        return Response(
            {
                **EventSignupSerializer(signup, context={"request": request}).data,
                "friend_id_notice": None,
                "user_steam": None,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["get"],
        permission_classes=[permissions.IsAuthenticated],
    )
    def eligibility(self, request: Request, pk: str | None = None) -> Response:
        """GET /api/events/<pk>/eligibility/?intent=main|maybe for the request
        user, or with ``on_behalf_of=<pk>`` for signing up that member. Never
        creates an OrgUser."""
        event = self.get_object()
        intent = request.query_params.get("intent", Commitment.MAIN)
        if intent not in Commitment.values:
            return Response(
                {"error": "intent must be 'main' or 'maybe'"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        target, error = _on_behalf_target(
            request, request.query_params.get("on_behalf_of")
        )
        if error is not None:
            return error
        if target is not None:
            decision = decide_on_behalf(
                event,
                request.user,
                target,
                intent=Commitment(intent),
                existing=EventSignup.objects.nocache()
                .filter(event=event, user=target)
                .first(),
                actor_membership=membership_facts(event, request.user, network=False),
                membership=membership_facts(event, target, network=False),
            )
            return Response(
                {
                    "admissible": decision.admissible,
                    "reasons": decision.result.as_dicts(),
                    "has_registered_steam_id": False,
                }
            )
        decision = decide_signup(
            event,
            request.user,
            intent=Commitment(intent),
            existing=EventSignup.objects.nocache()
            .filter(event=event, user=request.user)
            .first(),
            membership=membership_facts(event, request.user, network=False),
        )
        return Response(
            {
                "admissible": decision.admissible,
                "reasons": decision.result.as_dicts(),
                "has_registered_steam_id": has_registered_steam_id(request.user),
            }
        )

    @action(detail=True, methods=["post"], url_path="admin-signup")
    def admin_signup(self, request: Request, pk: str | None = None) -> Response:
        """Admin adds a user to the event signup list.
        POST /api/events/<pk>/admin-signup/
        {"user_id": <pk>, "reason"?: str, "acknowledged_codes"?: [str]}
        """
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        override = parse_override_request(request.data)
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
                acknowledged_codes=override.acknowledged_codes,
                membership=membership_facts(event, user),
            )
            return Response(
                EventSignupSerializer(signup, context={"request": request}).data,
                status=status.HTTP_201_CREATED,
            )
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
        override = parse_override_request(request.data)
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

        facts = PlacementFacts(
            membership_facts(signup.event, signup.user, network=False), None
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
                    acknowledged_codes=override.acknowledged_codes,
                    facts=facts,
                )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            EventSignupSerializer(result, context={"request": request}).data
        )

    @action(detail=True, methods=["post"])
    def place(self, request: Request, pk: str | None = None) -> Response:
        """Staff place a signup on a roster's main or fill list, or in a seat."""
        signup = self.get_object()
        event = signup.event
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            body = PlaceSignupIn.model_validate(request.data)
        except PydanticValidationError as exc:
            return Response(
                {"error": "; ".join(template_error_messages(exc))},
                status=status.HTTP_400_BAD_REQUEST,
            )
        seat = (
            EventRosterSeat.objects.nocache()
            .filter(pk=body.seat_id, roster__event=event, roster__key=body.roster_key)
            .first()
            if body.seat_id is not None
            else None
        )
        facts = PlacementFacts(
            membership_facts(event, signup.user),
            seat_role_ids(event, signup.user, seat) if seat is not None else None,
        )
        try:
            result = staff_place(
                signup,
                target=PlacementTarget(
                    body.roster_key,
                    body.list,
                    seat_id=body.seat_id,
                    force_main=body.force_main,
                ),
                actor=SignupActor.for_request_on(
                    request, signup.user, event, staff_only=True
                ),
                reason=body.reason,
                acknowledged=body.acknowledged_codes,
                facts=facts,
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            EventSignupSerializer(result.signup, context={"request": request}).data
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
        membership = None if is_staff else membership_facts(signup.event, signup.user)
        try:
            return Response(
                EventSignupSerializer(
                    reinstate_signup(
                        signup,
                        actor=SignupActor.for_request_on(
                            request, signup.user, signup.event, staff_only=is_staff
                        ),
                        for_staff_placement=is_staff,
                        reason=reason,
                        membership=membership,
                    ),
                    context={"request": request},
                ).data
            )
        except SignupRefused as exc:
            return _signup_refusal(exc)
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

    @action(detail=True, methods=["post"], url_path="friend-id")
    def friend_id(self, request: Request, pk: str | None = None) -> Response:
        """Staff fill the signed-up user's missing Friend ID.
        POST /api/events/signups/<pk>/friend-id/ {"steam_account_id": str}
        """
        signup = self.get_object()
        if (
            not has_event_staff_access(request.user, signup.event)
            or signup.user_id == request.user.pk
        ):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            body = StaffFriendIdIn.model_validate(request.data)
        except PydanticValidationError:
            return Response(
                {"error": "Enter a Friend ID.", "code": "invalid_friend_id"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            updated = staff_set_friend_id(
                signup, body.steam_account_id, actor=request.user
            )
        except DjangoValidationError as exc:
            return _staff_friend_id_error(
                exc, signup, body.steam_account_id, actor=request.user
            )
        return Response(
            EventSignupSerializer(
                self.get_queryset().get(pk=updated.pk), context={"request": request}
            ).data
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
                recipient_membership=membership_facts(signup.event, recipient),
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


def _staff_friend_id_error(
    exc: DjangoValidationError, signup: EventSignup, fid: str, *, actor: CustomUser
) -> Response:
    user = signup.user
    logger.info(
        "signup_friend_id_refused",
        system="events",
        subsystem="views",
        actor_id=actor.pk,
        user_id=user.pk,
        event_id=signup.event_id,
        signup_id=signup.pk,
        code=exc.code,
    )
    if exc.code == "duplicate_friend_id":
        holder = steam_account_id_holder(int(fid), exclude_pk=user.pk)
        if holder is not None:
            return Response(
                steam_account_id_conflict_payload(int(fid), holder),
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            {"error": exc.messages[0], "code": exc.code},
            status=status.HTTP_409_CONFLICT,
        )
    return Response(
        {"error": exc.messages[0], "code": exc.code},
        status=friend_id_error_status(exc.code),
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
