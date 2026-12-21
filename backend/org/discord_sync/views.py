from datetime import timedelta

from django.utils import timezone
from pydantic import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from discordbot.membership_limits import MANUAL_RECONCILE_COOLDOWN_S
from discordbot.models import DiscordMembershipSource
from org.discord_sync import config, health
from org.discord_sync.schemas import (
    MembershipSyncPatch,
    MembershipSyncReconcile,
    MembershipSyncStatus,
)
from org.models import Organization, OrgDiscordMembershipSync
from org.permissions import IsOrgAdmin


def status_payload(org: Organization) -> dict[str, object]:
    sync = OrgDiscordMembershipSync.objects.nocache().filter(organization=org).first()
    if sync is None:
        sync = OrgDiscordMembershipSync(
            organization=org, guild_id=org.discord_server_id or ""
        )
    source = (
        DiscordMembershipSource.objects.nocache().filter(guild_id=sync.guild_id).first()
    )
    state, reason = health.derive(sync, source, timezone.now())
    if state == "healthy" and health.manual_repair_queued(sync):
        state = "queued"
    return MembershipSyncStatus(
        enabled=sync.enabled,
        generation=sync.generation,
        guild_id=sync.guild_id or None,
        state=state,
        reason=reason,
        last_attempt_at=sync.last_attempt_at,
        last_success_at=sync.last_success_at,
        next_reconcile_at=sync.next_reconcile_at,
        manual_reconcile_available_at=(
            sync.last_manual_reconcile_at
            + timedelta(seconds=MANUAL_RECONCILE_COOLDOWN_S)
            if sync.last_manual_reconcile_at is not None
            else None
        ),
        summary=sync.last_summary,
        run_id=sync.current_run_id,
    ).model_dump(mode="json")


class MembershipSyncView(APIView):
    permission_classes = [IsOrgAdmin]
    parser_classes = [JSONParser]

    def organization(self, request: Request, org_id: int) -> Organization:
        org = get_object_or_404(Organization.objects.nocache(), pk=org_id)
        self.check_object_permissions(request, org)
        return org

    def get(self, request: Request, org_id: int) -> Response:
        return Response(status_payload(self.organization(request, org_id)))

    def patch(self, request: Request, org_id: int) -> Response:
        org = self.organization(request, org_id)
        try:
            body = MembershipSyncPatch.model_validate(request.data)
        except ValidationError:
            return Response(
                {
                    "code": "invalid_request",
                    "error": "Invalid membership sync configuration.",
                },
                status=400,
            )
        config.set_enabled(
            org,
            enabled=body.enabled,
            expected_generation=body.expected_generation,
            actor=request.user,
        )
        return Response(status_payload(org))


class MembershipSyncReconcileView(MembershipSyncView):
    http_method_names = ["post", "options"]

    def post(self, request: Request, org_id: int) -> Response:
        org = self.organization(request, org_id)
        try:
            body = MembershipSyncReconcile.model_validate(request.data)
        except ValidationError:
            return Response(
                {"code": "invalid_request", "error": "Invalid reconciliation request."},
                status=400,
            )
        config.request_reconcile(org, expected_generation=body.expected_generation)
        return Response(status_payload(org), status=202)
