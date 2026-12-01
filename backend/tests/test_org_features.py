"""Test endpoints for the org locked features E2E specs (TEST=true only).

Routes under /api/tests/ (tests/urls.py):

- POST login-org-features/<role>/: log in as a locked features test user
  (tests.data.org_features.ORG_FEATURES_ROLE_USERS).
- GET org-features/data/: the seeded orgs, users, events and templates.
- POST org-features/reset/: rebuild the ledger, promo sends, point values,
  events, templates, switches and roles; returns the same body as data/.
  An optional JSON body {"release_gate": true} turns the leadership staff
  release gate on with the closed snapshots left pending;
  {"captain_feedback_private": true} hides captain feedback from captains;
  {"external_contacts": true} seeds audiences and imported external contacts.
"""

from dataclasses import asdict
from datetime import timedelta
from typing import Literal
from unittest.mock import patch

from django.contrib.auth import login
from django.test import TestCase, override_settings
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from common.utils import isTestEnvironment
from discordbot.membership_fetch import AccessProof, roster_digest
from discordbot.membership_schemas import DiscordMemberPayload, Snowflake
from discordbot.models import DiscordMembershipSource
from org.discord_sync import checks, config, runs, sources
from org.discord_sync.gates import request_member_check
from org.models import Organization, OrgDiscordMembershipCheck, OrgUser
from tests.data.org_features import (
    ORG_FEATURES_ROLE_USERS,
    SYNC_ALTERNATE_GUILD_ID,
    SYNC_BOT_ID,
    SYNC_GUILD_ID,
)
from tests.populate.org_features import (
    org_features_test_data,
    populate_org_features_data,
    reset_org_features_data,
)


def _not_found() -> Response:
    return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_org_features(request: Request, role: str) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    data = ORG_FEATURES_ROLE_USERS.get(role)
    if data is None:
        return Response(
            {"detail": f"Unknown role. One of: {', '.join(ORG_FEATURES_ROLE_USERS)}"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    user = CustomUser.objects.filter(pk=data.pk).first()
    if user is None:
        return Response(
            {"detail": "Test user not populated. Run db::populate first."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return Response(
        {"success": True, "user": {"pk": user.pk, "username": user.username}}
    )


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def org_features_data(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    return Response(org_features_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_org_features(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    release_gate = request.data.get("release_gate", False)
    if not isinstance(release_gate, bool):
        return Response(
            {"detail": "release_gate must be true or false."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    audiences = request.data.get("audiences", False)
    if not isinstance(audiences, bool):
        return Response(
            {"detail": "audiences must be true or false."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    captain_feedback_private = request.data.get("captain_feedback_private", False)
    if not isinstance(captain_feedback_private, bool):
        return Response(
            {"detail": "captain_feedback_private must be true or false."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    external_contacts = request.data.get("external_contacts", False)
    if not isinstance(external_contacts, bool):
        return Response(
            {"detail": "external_contacts must be true or false."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        reset_org_features_data(
            release_gate=release_gate,
            audiences=audiences,
            captain_feedback_private=captain_feedback_private,
            external_contacts=external_contacts,
        )
    )


class MembershipObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: Literal[40]
    discord_id: Snowflake
    state: Literal["present", "absent"]
    member: DiscordMemberPayload | None = None
    defer: bool = False
    token: str | None = Field(default=None, min_length=1, max_length=128)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def observe_discord_membership(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    try:
        body = MembershipObservation.model_validate(request.data)
    except ValidationError:
        return Response({"detail": "Invalid observation."}, status=400)
    org = Organization.objects.nocache().get(pk=body.org_id)
    if org.discord_server_id not in {SYNC_GUILD_ID, SYNC_ALTERNATE_GUILD_ID}:
        return Response({"detail": "Synthetic guild required."}, status=400)
    user = (
        CustomUser.objects.nocache()
        .filter(pk__gte=7300, pk__lt=7330, discordId=body.discord_id)
        .first()
    )
    if user is None:
        return Response({"detail": "Synthetic user required."}, status=400)
    if body.member and (body.member.discord_id != body.discord_id or body.member.bot):
        return Response({"detail": "Member identity mismatch."}, status=400)
    source = (
        DiscordMembershipSource.objects.nocache()
        .filter(guild_id=org.discord_server_id)
        .first()
    )
    if source is None or not sources.is_live(source, timezone.now()):
        claimed = sources.claim(
            org.discord_server_id, producer_label="e2e", current_owner_token=None
        )
        if isinstance(claimed, sources.SourceConflict):
            return Response({"detail": "Synthetic source owned."}, status=409)
    token = body.token
    if token is None:
        request_member_check(org, user, origin="hint")
        handles = checks.claim(scope="pending", run_id=None, now=timezone.now())
        handle = next(
            (
                h
                for h in handles
                if h.discord_id == body.discord_id
                and h.guild_id == org.discord_server_id
            ),
            None,
        )
        if handle is None:
            return Response({"detail": "No current check claim."}, status=409)
        token = handle.token
        if body.defer:
            return Response({"token": token})
    elif (
        not OrgDiscordMembershipCheck.objects.nocache()
        .filter(
            organization=org,
            discord_id=body.discord_id,
            token_hash=runs.token_hash(token),
        )
        .exists()
    ):
        return Response({"detail": "Unknown synthetic check."}, status=400)
    proof = AccessProof(SYNC_BOT_ID, org.discord_server_id, timezone.now())
    member = body.member or DiscordMemberPayload(
        discord_id=body.discord_id,
        username=user.username,
        nick=user.nickname,
        bot=False,
    )
    counts = checks.apply_results(
        [
            checks.CheckResult(
                token=token,
                state=body.state,
                member=member if body.state == "present" else None,
                access_proof=proof,
            )
        ],
        now=timezone.now(),
    )
    return Response(asdict(counts))


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def repair_discord_membership(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    org = Organization.objects.nocache().filter(pk=40).first()
    if org is None or org.discord_server_id not in {
        SYNC_GUILD_ID,
        SYNC_ALTERNATE_GUILD_ID,
    }:
        return Response({"detail": "Synthetic guild required."}, status=400)
    source = (
        DiscordMembershipSource.objects.nocache()
        .filter(guild_id=org.discord_server_id)
        .first()
    )
    if source is None or not sources.is_live(source, timezone.now()):
        claimed = sources.claim(
            org.discord_server_id, producer_label="e2e", current_owner_token=None
        )
        if isinstance(claimed, sources.SourceConflict):
            return Response({"detail": "Synthetic source owned."}, status=409)
    handles = runs.claim_due(
        limit=1, guild_id=org.discord_server_id, now=timezone.now()
    )
    if not handles or handles[0].org_id != org.pk:
        return Response({"detail": "No queued synthetic repair."}, status=409)
    handle = handles[0]
    roster = [
        DiscordMemberPayload(
            discord_id=row.user.discordId,
            username=row.user.username,
            nick=row.guild_nickname,
            bot=False,
        )
        for row in OrgUser.objects.nocache()
        .active()
        .filter(
            organization=org,
            user_id__gte=7300,
            user_id__lt=7330,
        )
        .exclude(user__discordId__isnull=True)
        .exclude(user__discordId="")
        .select_related("user")
    ]
    if roster:
        runs.stage_page(
            handle.run_id, lease_token=handle.lease_token, page_index=0, members=roster
        )
    outcome = runs.finalize(
        handle.run_id,
        lease_token=handle.lease_token,
        page_count=int(bool(roster)),
        raw_count=len(roster) + 1,
        human_count=len(roster),
        digest=roster_digest(roster),
        bot_id=SYNC_BOT_ID,
    )
    if outcome != "ready":
        return Response({"detail": outcome}, status=409)
    for _ in range(5):
        progress = runs.advance(handle.run_id, lease_token=handle.lease_token)
        if progress.complete:
            runs.finish(handle.run_id, lease_token=handle.lease_token)
            return Response({"complete": True})
        if progress.phase == "checking":
            check_handles = checks.claim(
                scope="run", run_id=handle.run_id, now=timezone.now()
            )
            proof = AccessProof(SYNC_BOT_ID, org.discord_server_id, timezone.now())
            checks.apply_results(
                [
                    checks.CheckResult(
                        token=h.token, state="absent", access_proof=proof
                    )
                    for h in check_handles
                ],
                now=timezone.now(),
            )
    return Response({"detail": "Synthetic repair incomplete."}, status=409)


@override_settings(
    TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test", ROOT_URLCONF="tests.urls"
)
class MembershipObservationEndpointTests(TestCase):
    url: str = "/discord-membership-sync/observe/"
    guild: str = SYNC_GUILD_ID
    discord_id: str = "730000000000007320"

    def setUp(self) -> None:
        self.client = APIClient()
        self.owner = CustomUser.objects.create(username="observe_owner")
        self.user = CustomUser.objects.create(
            pk=7320, username="of_sync_member", discordId=self.discord_id
        )
        self.org = Organization.objects.create(
            pk=40,
            name="Synthetic sync",
            owner=self.owner,
            discord_server_id=self.guild,
        )
        self.membership = OrgUser.objects.create(organization=self.org, user=self.user)
        config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )

    def observe(self, state: str = "absent") -> Response:
        return self.client.post(
            self.url,
            {
                "org_id": self.org.pk,
                "discord_id": self.discord_id,
                "state": state,
            },
            format="json",
        )

    @override_settings(TEST=False)
    def test_observe_endpoint_404_outside_test_env(self) -> None:
        self.assertEqual(self.observe().status_code, 404)
        self.membership.refresh_from_db()
        self.assertTrue(self.membership.is_active)

    def test_observe_endpoint_applies_through_fences(self) -> None:
        self.org.staff.add(self.user)
        self.org.promoters.add(self.user)
        response = self.observe()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["applied"], 1)
        self.membership.refresh_from_db()
        self.assertFalse(self.membership.is_active)
        self.assertFalse(self.org.staff.filter(pk=self.user.pk).exists())
        self.assertFalse(self.org.promoters.filter(pk=self.user.pk).exists())
        check = OrgDiscordMembershipCheck.objects.get(organization=self.org)
        self.assertIsNotNone(check.claimed_at)
        self.assertIsNotNone(check.source_epoch)
        self.assertIsNotNone(check.baseline_revision)
        self.assertEqual(self.observe("present").data["applied"], 1)
        self.membership.refresh_from_db()
        self.assertTrue(self.membership.is_active)
        self.assertFalse(self.org.staff.filter(pk=self.user.pk).exists())

    def test_deferred_observation_is_stale_after_guild_switch(self) -> None:
        response = self.client.post(
            self.url,
            {
                "org_id": 40,
                "discord_id": self.discord_id,
                "state": "absent",
                "defer": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.org.discord_server_id = "730000000000000042"
        self.org.save(update_fields=["discord_server_id"])
        result = self.client.post(
            self.url,
            {
                "org_id": 40,
                "discord_id": self.discord_id,
                "state": "absent",
                "token": response.data["token"],
            },
            format="json",
        )
        self.assertEqual(result.data["stale"], 1)
        self.membership.refresh_from_db()
        self.assertTrue(self.membership.is_active)

    def test_synthetic_repair_uses_real_run_protocol(self) -> None:
        self.assertEqual(self.observe("present").status_code, 200)
        result = self.client.post("/discord-membership-sync/repair/")
        self.assertEqual(result.status_code, 200, result.content)
        sync = self.org.discord_membership_sync
        sync.refresh_from_db()
        self.assertEqual(sync.state, "healthy")
        self.assertIsNotNone(sync.last_success_at)

    def test_observe_endpoint_rejects_other_orgs_and_guilds(self) -> None:
        response = self.client.post(
            self.url,
            {
                "org_id": 1,
                "discord_id": self.discord_id,
                "state": "absent",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.org.discord_server_id = "900000000000000099"
        self.org.save(update_fields=["discord_server_id"])
        self.assertEqual(self.observe().status_code, 400)

    def test_reset_restores_membership_roles_and_disables_sync(self) -> None:
        populate_org_features_data()
        fixture = org_features_test_data()
        self.assertIn("membership_sync", fixture)
        data = fixture["membership_sync"]
        staff = data["users"]["staff"]
        org = Organization.objects.get(pk=40)
        org.discord_server_id = self.guild
        org.save(update_fields=["discord_server_id"])
        sync = org.discord_membership_sync
        config.set_enabled(
            org, enabled=True, expected_generation=sync.generation, actor=self.owner
        )
        response = self.client.post(
            self.url,
            {
                "org_id": 40,
                "discord_id": staff["discord_id"],
                "state": "absent",
            },
            format="json",
        )
        self.assertEqual(response.data["applied"], 1)
        reset_org_features_data()
        org.refresh_from_db()
        sync.refresh_from_db()
        self.assertFalse(sync.enabled)
        self.assertIsNone(org.discord_server_id)
        member = OrgUser.objects.get(pk=staff["org_user_pk"])
        self.assertTrue(member.is_active)
        self.assertIsNone(member.deactivated_at)
        self.assertEqual(member.deactivation_reason, "")
        self.assertTrue(org.staff.filter(pk=staff["pk"]).exists())
        self.assertTrue(org.promoters.filter(pk=staff["pk"]).exists())

    def test_observe_endpoint_does_not_bypass_access_proof(self) -> None:
        old = timezone.now() - timedelta(minutes=5)
        with patch(
            "tests.test_org_features.AccessProof",
            return_value=AccessProof("730000000000000041", self.guild, old),
        ):
            response = self.observe()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["stale"], 1)
        self.membership.refresh_from_db()
        self.assertTrue(self.membership.is_active)
