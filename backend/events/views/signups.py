from typing import Any

from django.db import transaction
from django.db.models import QuerySet
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from events.admission import ensure_self_serve
from events.discord.state import signup_list_queryset
from events.eligibility import recheck_signup
from events.exceptions import SpotTransferRefused
from events.ledger import SignupActor
from events.models import EventSignup
from events.overrides import parse_override_request, parse_staff_reason
from events.permissions import has_event_staff_access
from events.ready_check import staff_confirm_signup
from events.serializers import EventSignupSerializer, SpotTransferRequestSerializer
from events.services import (
    TRANSFER_REFUSAL_MESSAGES,
    approve_signup,
    cancel_signup,
    demote_to_waitlist,
    reinstate_signup,
    reject_signup,
    transfer_spot,
    unconfirm_signup,
)
from events.services import void_withdrawal as void_withdrawal_service
from org.mmr import OrgMmrError, game_for_event, validate_org_mmr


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
