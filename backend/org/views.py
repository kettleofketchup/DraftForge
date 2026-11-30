"""
Organization Views

Handles org admin functionality including claim request management.
"""

from typing import Any
from uuid import uuid4

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from events.signups.ledger import ActorRole, SignupActor, SignupMeans
from org.models import OrgLog
from org.permissions import IsOrgStaff
from org.profile_merge import merge_profiles
from org.serializers import ProfileClaimRequestSerializer
from telemetry.logging import get_logger
from user.models import ProfileClaimRequest

log = get_logger(__name__)


class ClaimRequestViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """
    ViewSet for managing profile claim requests.

    Org staff can list, approve, or reject claim requests for their organization.
    """

    serializer_class = ProfileClaimRequestSerializer
    permission_classes = [IsAuthenticated, IsOrgStaff]

    def get_queryset(self) -> QuerySet[ProfileClaimRequest]:
        """Filter to requests for organizations the user is staff of."""
        user = self.request.user

        if user.is_superuser:
            return ProfileClaimRequest.objects.all()

        admin_org_ids = set(user.admin_organizations.values_list("pk", flat=True))
        staff_org_ids = set(user.staff_organizations.values_list("pk", flat=True))
        org_ids = admin_org_ids | staff_org_ids
        return ProfileClaimRequest.objects.filter(organization_id__in=org_ids)

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """List claim requests, optionally filtered by status."""
        queryset = self.get_queryset()

        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        org_id = request.query_params.get("organization")
        if org_id:
            queryset = queryset.filter(organization_id=org_id)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        """
        Approve a claim request and perform the profile merge.

        This transfers all data and references from target_user to claimer,
        then deletes target_user.
        """
        claim_request = self.get_object()

        if claim_request.status != ProfileClaimRequest.Status.PENDING:
            return Response(
                {"error": f"Request is already {claim_request.status}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        claimer = claim_request.claimer
        target_user = claim_request.target_user

        if target_user is None or target_user.discordId:
            reason = (
                "Target profile no longer exists"
                if target_user is None
                else "Target profile now has a Discord account linked"
            )
            if not self._mark_reviewed(
                claim_request,
                ProfileClaimRequest.Status.REJECTED,
                request.user,
                rejection_reason=reason,
            ):
                return self._already_reviewed()
            return Response({"error": reason}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            if not self._mark_reviewed(
                claim_request, ProfileClaimRequest.Status.APPROVED, request.user
            ):
                return self._already_reviewed()

            target_pk = target_user.pk
            target_steamid = target_user.steamid

            self._merge_profiles(
                claimer,
                target_user,
                actor=SignupActor(
                    user=request.user,
                    role=ActorRole.STAFF,
                    means=SignupMeans.WEB,
                    correlation_id=f"claim-{uuid4().hex[:12]}",
                ),
            )

            OrgLog.objects.create(
                organization=claim_request.organization,
                actor=request.user,
                action="approve_claim",
                target_user=claimer,
                details={
                    "merged_profile_id": target_pk,
                    "merged_steamid": target_steamid,
                },
            )

            log.info(
                "claim_approved",
                system="org",
                subsystem="views",
                user_id=claimer.pk,
                target_user_id=target_pk,
                target_steamid=target_steamid,
            )

        return Response(
            {"message": "Claim approved. Profiles have been merged."},
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        """Reject a claim request."""
        claim_request = self.get_object()

        if claim_request.status != ProfileClaimRequest.Status.PENDING:
            return Response(
                {"error": f"Request is already {claim_request.status}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reason = request.data.get("reason", "")

        if not self._mark_reviewed(
            claim_request,
            ProfileClaimRequest.Status.REJECTED,
            request.user,
            rejection_reason=reason,
        ):
            return self._already_reviewed()

        OrgLog.objects.create(
            organization=claim_request.organization,
            actor=request.user,
            action="reject_claim",
            target_user=claim_request.claimer,
            details={
                "target_profile_id": claim_request.target_user_id,
                "reason": reason,
            },
        )

        return Response(
            {"message": "Claim request rejected."},
            status=status.HTTP_200_OK,
        )

    @staticmethod
    def _mark_reviewed(
        claim_request: ProfileClaimRequest,
        new_status: ProfileClaimRequest.Status,
        reviewer: CustomUser,
        rejection_reason: str | None = None,
    ) -> bool:
        fields: dict[str, Any] = {
            "status": new_status,
            "reviewed_by": reviewer,
            "reviewed_at": timezone.now(),
        }
        if rejection_reason is not None:
            fields["rejection_reason"] = rejection_reason
        updated = ProfileClaimRequest.objects.filter(
            pk=claim_request.pk, status=ProfileClaimRequest.Status.PENDING
        ).update(**fields)
        if not updated:
            return False
        for name, value in fields.items():
            setattr(claim_request, name, value)
        return True

    @staticmethod
    def _already_reviewed() -> Response:
        return Response(
            {"error": "Request was already reviewed"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    def _merge_profiles(
        self, claimer: CustomUser, target_user: CustomUser, *, actor: SignupActor
    ) -> None:
        merge_profiles(claimer, target_user, actor=actor)
