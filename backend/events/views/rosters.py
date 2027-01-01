"""Staff seat endpoints (#522): hold, grant, release and cancel a hold."""

from typing import Any

from django.db.models import QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from pydantic import ValidationError as PydanticValidationError
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from events.constants import ActorRole, SignupAction, SignupMeans
from events.eligibility.membership import membership_facts
from events.models import Event, EventRosterSeat, EventSignup
from events.permissions import has_event_staff_access
from events.rosters.materialize import ensure_rosters
from events.rosters.read import seat_payload
from events.rosters.schemas import (
    GrantSeatIn,
    HoldSeatIn,
    ReleaseSeatIn,
    template_error_messages,
)
from events.rosters.seats import (
    SeatRefused,
    cancel_hold,
    hold_seat,
    release_seat,
)
from events.rosters.staff import (
    PlacementFacts,
    PlacementTarget,
    seat_role_ids,
    staff_place,
)
from events.signups.ledger import SignupActor
from events.signups.serializers import EventSignupSerializer


def _invalid(exc: PydanticValidationError) -> Response:
    return Response(
        {"error": "; ".join(template_error_messages(exc))},
        status=status.HTTP_400_BAD_REQUEST,
    )


def _refused(exc: ValueError) -> Response:
    return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


def _staff_actor(
    request: Request, event: Event, subject: CustomUser | None = None
) -> SignupActor:
    if subject is None:
        return SignupActor(
            user=request.user, role=ActorRole.STAFF, means=SignupMeans.WEB
        )
    return SignupActor.for_request_on(request, subject, event, staff_only=True)


class RosterSeatHoldMixin:
    """``POST /api/events/<pk>/rosters/<key>/seats/`` on the event viewset."""

    get_object: Any

    @action(
        detail=True,
        methods=["post"],
        url_path=r"rosters/(?P<key>[a-z0-9][a-z0-9_-]{0,31})/seats",
        permission_classes=[permissions.IsAuthenticated],
    )
    def hold_roster_seat(
        self, request: Request, pk: str | None = None, key: str = ""
    ) -> Response:
        event = self.get_object()
        if not has_event_staff_access(request.user, event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        roster = next((r for r in ensure_rosters(event) if r.key == key), None)
        if roster is None:
            raise Http404("No such roster.")
        try:
            body = HoldSeatIn.model_validate(request.data)
        except PydanticValidationError as exc:
            return _invalid(exc)
        roster.event = event
        try:
            seat = hold_seat(
                roster,
                actor=_staff_actor(request, event),
                discord_id=body.discord_id,
                note=body.note,
            )
        except SeatRefused as exc:
            return _refused(exc)
        return Response(seat_payload(seat, staff=True), status=status.HTTP_201_CREATED)


class EventRosterSeatViewSet(viewsets.GenericViewSet):
    """``/api/events/roster-seats/<id>/``: grant, release, and DELETE a held seat."""

    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self) -> QuerySet[EventRosterSeat]:
        return EventRosterSeat.objects.nocache().select_related(
            "roster__event__organization", "signup__user"
        )

    def _staff_seat(self, request: Request) -> EventRosterSeat | Response:
        seat = self.get_object()
        if not has_event_staff_access(request.user, seat.roster.event):
            return Response(status=status.HTTP_403_FORBIDDEN)
        return seat

    def _changed(
        self, request: Request, seat: EventRosterSeat, signup: EventSignup | None
    ) -> Response:
        return Response(
            {
                "seat": seat_payload(seat, staff=True),
                "signup": EventSignupSerializer(
                    signup, context={"request": request}
                ).data
                if signup is not None
                else None,
            }
        )

    @action(detail=True, methods=["post"])
    def grant(self, request: Request, pk: str | None = None) -> Response:
        seat = self._staff_seat(request)
        if isinstance(seat, Response):
            return seat
        try:
            body = GrantSeatIn.model_validate(request.data)
        except PydanticValidationError as exc:
            return _invalid(exc)
        event = seat.roster.event
        signup = get_object_or_404(
            EventSignup.objects.nocache(), pk=body.signup_id, event=event
        )
        facts = PlacementFacts(
            membership_facts(event, signup.user),
            seat_role_ids(event, signup.user, seat),
        )
        try:
            result = staff_place(
                signup,
                target=PlacementTarget(seat.roster.key, "seat", seat_id=seat.pk),
                actor=_staff_actor(request, event, signup.user),
                reason=body.reason,
                acknowledged=body.acknowledged_codes,
                facts=facts,
                action=SignupAction.SEAT_GRANTED,
            )
        except ValueError as exc:
            return _refused(exc)
        seat = self.get_queryset().get(pk=seat.pk)
        return self._changed(request, seat, result.signup)

    @action(detail=True, methods=["post"])
    def release(self, request: Request, pk: str | None = None) -> Response:
        seat = self._staff_seat(request)
        if isinstance(seat, Response):
            return seat
        try:
            body = ReleaseSeatIn.model_validate(request.data)
        except PydanticValidationError as exc:
            return _invalid(exc)
        signup_id = seat.signup_id
        occupant = seat.signup.user if seat.signup is not None else None
        try:
            seat = release_seat(
                seat,
                actor=_staff_actor(request, seat.roster.event, occupant),
                reason=body.reason,
                to=body.to,
            )
        except SeatRefused as exc:
            return _refused(exc)
        signup = (
            EventSignup.objects.nocache().filter(pk=signup_id).first()
            if signup_id is not None
            else None
        )
        return self._changed(request, seat, signup)

    def destroy(self, request: Request, pk: str | None = None) -> Response:
        seat = self._staff_seat(request)
        if isinstance(seat, Response):
            return seat
        try:
            cancel_hold(seat, actor=_staff_actor(request, seat.roster.event))
        except SeatRefused as exc:
            return _refused(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)
