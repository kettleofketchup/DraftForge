"""POST /api/organizations/<org_id>/members/<user_id>/proof/ (#505)."""

from __future__ import annotations

from typing import Any
from unittest import mock

from django.urls import reverse
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from common.game import GameType
from events.constants import SignupStatus
from events.models import EventSignup
from events.tests.base import EventTestCase
from league.models import League
from org.models import Organization, OrgUser, OrgUserGameMmr
from org.models_profiles import PlayerDotaProfile

SHOT = "https://cdn.example.com/rank.png"


class ProofEndpointTests(EventTestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.event = self.make_event(
            require_validated_proof=True,
            discord_require_rank_screenshot=True,
            tournament_league=self.league,
        )
        self.member = self.make_user(steamid=76561198000060606)
        self.org_user = OrgUser.objects.get(user=self.member, organization=self.org)
        profile = PlayerDotaProfile(org_user=self.org_user, rank_medal="Legend")
        profile.declare_rank("previous")
        profile.rank_screenshot = SHOT
        profile.save()
        self.profile = profile
        self.signup = EventSignup.objects.create(
            event=self.event,
            user=self.member,
            status=SignupStatus.PENDING_APPROVAL,
            unmet_requirements=["proof_missing"],
        )

    def url(
        self, user: CustomUser | None = None, org: Organization | None = None
    ) -> str:
        return reverse(
            "validate-member-proof",
            kwargs={
                "org_id": (org or self.org).pk,
                "user_pk": (user or self.member).pk,
            },
        )

    def post(self, actor: CustomUser | None, body: dict[str, Any], **kw: Any) -> Any:
        if actor is not None:
            self.client.force_authenticate(actor)
        return self.client.post(self.url(**kw), body, format="json")

    def test_org_staff_validates_and_recheck_passes(self) -> None:
        with capture_logs() as logs:
            resp = self.post(self.admin, {"metric": "rank_medal", "valid": True})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIsNotNone(resp.json()["rank_medal"])
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.rank_proof_validated_by, self.admin)
        self.signup.refresh_from_db()
        self.assertNotIn("proof_missing", self.signup.unmet_requirements)
        event = next(e for e in logs if e["event"] == "proof_validated")
        self.assertEqual(event["system"], "org")
        self.assertEqual(event["subsystem"], "proof")
        self.assertEqual(event["metric"], "rank_medal")
        self.assertTrue(event["valid"])

    def test_invalidate_restores_the_reason(self) -> None:
        self.post(self.admin, {"metric": "rank_medal", "valid": True})
        resp = self.post(self.admin, {"metric": "rank_medal", "valid": False})
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.json()["rank_medal"])
        self.signup.refresh_from_db()
        self.assertIn("proof_missing", self.signup.unmet_requirements)

    def test_event_staff_with_signup_allowed(self) -> None:
        resp = self.post(
            self.league_staff,
            {"metric": "rank_medal", "valid": True, "event_id": self.event.pk},
        )
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_event_staff_without_event_or_signup_forbidden(self) -> None:
        self.assertEqual(
            self.post(
                self.league_staff, {"metric": "rank_medal", "valid": True}
            ).status_code,
            403,
        )
        other = self.make_user()
        resp = self.post(
            self.league_staff,
            {"metric": "rank_medal", "valid": True, "event_id": self.event.pk},
            user=other,
        )
        self.assertEqual(resp.status_code, 403)

    def test_event_from_another_org_forbidden(self) -> None:
        other_org = Organization.objects.create(name="Other", owner=self.unrelated_user)
        League.objects.create(name="Other League", organization=other_org)
        resp = self.post(
            self.league_staff,
            {"metric": "rank_medal", "valid": True, "event_id": self.event.pk},
            org=other_org,
        )
        self.assertEqual(resp.status_code, 403)

    def test_member_and_anonymous_refused(self) -> None:
        self.assertEqual(
            self.post(self.member, {"metric": "rank_medal", "valid": True}).status_code,
            403,
        )
        self.client.force_authenticate(None)
        self.assertIn(
            self.post(None, {"metric": "rank_medal", "valid": True}).status_code,
            (401, 403),
        )

    def test_non_member_404(self) -> None:
        resp = self.post(
            self.admin,
            {"metric": "rank_medal", "valid": True},
            user=self.unrelated_user,
        )
        self.assertEqual(resp.status_code, 404)

    def test_bad_body_400(self) -> None:
        for body in ({"metric": "elo", "valid": True}, {"metric": "mmr"}, {}):
            with self.subTest(body=body):
                self.assertEqual(self.post(self.admin, body).status_code, 400)

    def test_nothing_to_validate_400(self) -> None:
        resp = self.post(self.admin, {"metric": "battlecup_tier", "valid": True})
        self.assertEqual(resp.status_code, 400)

    def test_mmr_without_an_org_mmr_400(self) -> None:
        resp = self.post(self.admin, {"metric": "mmr", "valid": True})
        self.assertEqual(resp.status_code, 400)
        self.org_user.refresh_from_db()
        self.assertFalse(self.org_user.has_active_dota_mmr)

    def test_changed_screenshot_409(self) -> None:
        resp = self.post(
            self.admin,
            {
                "metric": "rank_medal",
                "valid": True,
                "screenshot": "https://cdn.example.com/old.png",
            },
        )
        self.assertEqual(resp.status_code, 409)
        self.profile.refresh_from_db()
        self.assertIsNone(self.profile.rank_proof_validated_at)
        resp = self.post(
            self.admin, {"metric": "rank_medal", "valid": True, "screenshot": SHOT}
        )
        self.assertEqual(resp.status_code, 200)

    def test_staff_cannot_validate_their_own_proof(self) -> None:
        staff = self.make_user(steamid=76561198000060607)
        staff_org_user = OrgUser.objects.get(user=staff, organization=self.org)
        self.org.admins.add(staff)
        profile = PlayerDotaProfile(org_user=staff_org_user, rank_medal="Legend")
        profile.declare_rank("previous")
        profile.rank_screenshot = SHOT
        profile.save()
        resp = self.post(staff, {"metric": "rank_medal", "valid": True}, user=staff)
        self.assertEqual(resp.status_code, 403)
        profile.refresh_from_db()
        self.assertIsNone(profile.rank_proof_validated_at)

    def test_mmr_valid_and_invalid(self) -> None:
        OrgUserGameMmr.objects.create(
            org_user=self.org_user, game_type=GameType.DOTA2, mmr=3000
        )
        resp = self.post(self.admin, {"metric": "mmr", "valid": True})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.org_user.refresh_from_db()
        self.assertTrue(self.org_user.has_active_dota_mmr)
        self.assertIsNotNone(self.org_user.dota_mmr_last_verified)
        resp = self.post(self.admin, {"metric": "mmr", "valid": False})
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.json()["mmr"])
        self.org_user.refresh_from_db()
        self.assertFalse(self.org_user.has_active_dota_mmr)
        self.assertIsNone(self.org_user.dota_mmr_last_verified)

    def test_invalidates_cache_after_commit(self) -> None:
        with mock.patch("org.proof.invalidate_after_commit") as spy:
            self.post(self.admin, {"metric": "rank_medal", "valid": True})
        spy.assert_called_once()
        invalidated = spy.call_args.args
        self.assertIn(
            self.org_user.pk, [o.pk for o in invalidated if isinstance(o, OrgUser)]
        )
