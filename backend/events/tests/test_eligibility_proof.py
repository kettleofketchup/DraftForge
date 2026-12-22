"""Staff-validated proof for gated skill metrics (#505)."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from app.models import CustomUser
from events.constants import SignupStatus
from events.eligibility import evaluate_signup
from events.eligibility_contract.reasons import FixKind, ReasonCode, Rule, Severity
from events.models import Event, EventRepeater, EventSignup, OrgEventDefaults
from events.schemas import SignupInputPatch
from events.signups import admission
from events.signups.input import apply_signup_input
from events.signups.lifecycle import process_rsvp
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from org.models import OrgUser
from org.models_profiles import PlayerDotaProfile

SHOT = "https://cdn.example.com/rank.png"
CUP = "https://cdn.example.com/cup.png"
PROOF_FIELDS = (
    "rank_proof_validated_at",
    "rank_proof_validated_by",
    "battlecup_proof_validated_at",
    "battlecup_proof_validated_by",
)


class ProofTestCase(EventTestCase):
    def proof_event(self, **fields: object) -> Event:
        return self.make_event(
            require_validated_proof=True,
            discord_require_rank_screenshot=True,
            discord_require_battlecup_screenshot=True,
            **fields,
        )

    def member(
        self, rank_status: str = "active", **profile_fields: object
    ) -> tuple[CustomUser, PlayerDotaProfile]:
        user = self.make_user(steamid=76561198000000000 + CustomUser.objects.count())
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        profile = PlayerDotaProfile(org_user=org_user, rank_medal="Legend")
        profile.declare_rank(rank_status)
        profile.rank_screenshot = SHOT
        profile.battlecup_screenshot = CUP
        profile.battle_cup_tier = 3
        for name, value in profile_fields.items():
            setattr(profile, name, value)
        profile.save()
        return user, profile

    def proof_reasons(self, event: Event, user: CustomUser) -> dict[str, object]:
        return {
            str(r.code): r
            for r in evaluate_signup(event, user).reasons
            if r.code in (ReasonCode.PROOF_MISSING, ReasonCode.PROOF_STALE)
        }


class ProofCheckTests(ProofTestCase):
    def test_missing_proof_names_the_metric(self) -> None:
        user, _ = self.member("previous")
        reasons = self.proof_reasons(self.proof_event(), user)
        reason = reasons["proof_missing"]
        self.assertEqual(reason.severity, Severity.NEEDS_APPROVAL)
        self.assertEqual(reason.rule, Rule.PROOF_REQUIRED)
        self.assertEqual(reason.params["metrics"], ["rank_medal"])
        self.assertIn("rank medal", reason.message)
        self.assertNotIn("proof_stale", reasons)

    def test_fresh_proof_passes(self) -> None:
        user, profile = self.member("previous")
        profile.rank_proof_validated_at = timezone.now() - timedelta(days=29)
        profile.save(update_fields=["rank_proof_validated_at"])
        self.assertEqual(self.proof_reasons(self.proof_event(), user), {})

    def test_stale_proof_uses_max_age(self) -> None:
        user, profile = self.member("never")
        profile.battlecup_proof_validated_at = timezone.now() - timedelta(days=10)
        profile.save(update_fields=["battlecup_proof_validated_at"])
        self.assertEqual(self.proof_reasons(self.proof_event(), user), {})
        reasons = self.proof_reasons(self.proof_event(proof_max_age_days=7), user)
        reason = reasons["proof_stale"]
        self.assertEqual(reason.params["metrics"], ["battlecup_tier"])
        self.assertIn("battle cup tier", reason.message)
        self.assertIn("7 days", reason.message)

    def test_mmr_proof_is_the_staff_mmr_verification(self) -> None:
        user, profile = self.member("active")
        profile.rank_proof_validated_at = timezone.now()
        profile.save(update_fields=["rank_proof_validated_at"])
        event = self.proof_event(min_mmr=1000)
        self.assertEqual(
            self.proof_reasons(event, user)["proof_missing"].params["metrics"],
            ["mmr"],
        )
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        org_user.has_active_dota_mmr = True
        org_user.dota_mmr_last_verified = timezone.now() - timedelta(days=40)
        org_user.save()
        self.assertEqual(
            self.proof_reasons(event, user)["proof_stale"].params["metrics"],
            ["mmr"],
        )

    def test_only_metrics_for_the_members_rank_apply(self) -> None:
        user, _ = self.member("never")
        reason = self.proof_reasons(self.proof_event(min_mmr=1000), user)[
            "proof_missing"
        ]
        self.assertEqual(reason.params["metrics"], ["battlecup_tier"])

    def test_mmr_proof_applies_without_a_declared_rank(self) -> None:
        user = self.make_user(steamid=76561198000000999)
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        org_user.has_active_dota_mmr = True
        org_user.dota_mmr_last_verified = timezone.now() - timedelta(days=100)
        org_user.save()
        event = self.proof_event(require_mmr_verified=True)
        self.assertEqual(
            self.proof_reasons(event, user)["proof_stale"].params["metrics"],
            ["mmr"],
        )

    def test_off_by_default(self) -> None:
        user, _ = self.member("previous")
        event = self.make_event(discord_require_rank_screenshot=True)
        self.assertEqual(self.proof_reasons(event, user), {})

    def test_ungated_event_needs_no_proof(self) -> None:
        user, _ = self.member("previous")
        event = self.make_event(require_validated_proof=True)
        self.assertEqual(self.proof_reasons(event, user), {})

    def test_pending_mode_holds_and_refuse_mode_refuses(self) -> None:
        user, _ = self.member("previous")
        held = self.proof_event(auto_approve=True)
        process_rsvp(held, user, actor=SYSTEM)
        signup = EventSignup.objects.get(event=held, user=user)
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)
        self.assertIn("proof_missing", signup.unmet_requirements)

        refused = self.proof_event(ineligible_signup_handling="refuse")
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(refused, user, actor=SYSTEM)
        reason = next(
            r
            for r in caught.exception.result.reasons
            if r.code == ReasonCode.PROOF_MISSING
        )
        kinds = [f.kind for f in reason.fixes]
        self.assertEqual(kinds[0], FixKind.SUBMIT_PROOF)
        self.assertIn(FixKind.CONTACT_HOST, kinds)

    def test_ticket_channel_is_offered(self) -> None:
        self.org.discord_server_id = "123456789012345678"
        self.org.save()
        user, _ = self.member("previous")
        event = self.proof_event(
            ineligible_signup_handling="refuse",
            refusal_fix_channel_id="223456789012345678",
        )
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        reason = next(
            r
            for r in caught.exception.result.reasons
            if r.code == ReasonCode.PROOF_MISSING
        )
        self.assertEqual(
            [f.kind for f in reason.fixes][:2],
            [FixKind.SUBMIT_PROOF, FixKind.OPEN_TICKET],
        )


class ProofInvalidationTests(ProofTestCase):
    def validated(self, rank_status: str) -> tuple[CustomUser, PlayerDotaProfile]:
        user, profile = self.member(rank_status)
        profile.rank_proof_validated_at = timezone.now()
        profile.rank_proof_validated_by = self.admin
        profile.battlecup_proof_validated_at = timezone.now()
        profile.battlecup_proof_validated_by = self.admin
        profile.save(update_fields=list(PROOF_FIELDS))
        return user, PlayerDotaProfile.objects.get(pk=profile.pk)

    def test_changing_medal_or_screenshot_clears_rank_proof(self) -> None:
        for field, value in (
            ("rank_medal", "Ancient"),
            ("rank_screenshot", "https://cdn.example.com/new.png"),
        ):
            with self.subTest(field=field):
                user, _ = self.validated("previous")
                org_user = OrgUser.objects.get(user=user, organization=self.org)
                event = self.proof_event()
                apply_signup_input(
                    org_user=org_user,
                    event=event,
                    patch=SignupInputPatch(**{field: value}),
                )
                profile = PlayerDotaProfile.objects.get(org_user=org_user)
                self.assertIsNone(profile.rank_proof_validated_at)
                self.assertIsNone(profile.rank_proof_validated_by_id)
                self.assertIsNotNone(profile.battlecup_proof_validated_at)
                self.assertIn("proof_missing", evaluate_signup(event, user).codes)

    def test_changing_tier_or_cup_screenshot_clears_battle_cup_proof(self) -> None:
        for field, value in (
            ("battle_cup_tier", 5),
            ("battlecup_screenshot", "https://cdn.example.com/cup2.png"),
        ):
            with self.subTest(field=field):
                user, profile = self.validated("never")
                setattr(profile, field, value)
                profile.save(update_fields=[field])
                profile.refresh_from_db()
                self.assertIsNone(profile.battlecup_proof_validated_at)
                self.assertIsNotNone(profile.rank_proof_validated_at)

    def test_resending_the_same_values_keeps_proof(self) -> None:
        user, _ = self.validated("previous")
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        apply_signup_input(
            org_user=org_user,
            event=self.proof_event(),
            patch=SignupInputPatch(rank_medal="Legend", rank_screenshot=SHOT),
        )
        profile = PlayerDotaProfile.objects.get(org_user=org_user)
        self.assertIsNotNone(profile.rank_proof_validated_at)

    def test_full_save_of_a_stale_instance_keeps_staff_invalidation(self) -> None:
        _, loaded = self.validated("previous")
        PlayerDotaProfile.objects.filter(pk=loaded.pk).update(
            rank_proof_validated_at=None, rank_proof_validated_by=None
        )
        loaded.mmr = 4321
        loaded.save()
        loaded.refresh_from_db()
        self.assertIsNone(loaded.rank_proof_validated_at)
        self.assertEqual(loaded.mmr, 4321)

    def test_full_save_with_a_new_screenshot_clears_proof(self) -> None:
        _, profile = self.validated("previous")
        profile.rank_screenshot = "https://cdn.example.com/other.png"
        profile.save()
        profile.refresh_from_db()
        self.assertIsNone(profile.rank_proof_validated_at)
        self.assertEqual(profile.rank_screenshot, "https://cdn.example.com/other.png")
        self.assertIsNotNone(profile.battlecup_proof_validated_at)

    def test_saving_unrelated_fields_keeps_proof(self) -> None:
        _, profile = self.validated("previous")
        profile.rank_medal = "Ancient"
        profile.save(update_fields=["pos_1"])
        profile.refresh_from_db()
        self.assertIsNotNone(profile.rank_proof_validated_at)


class ProofSeriesTests(ProofTestCase):
    def test_turning_proof_off_on_one_event_leaves_the_others(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Weekly",
            frequency="weekly",
            day_of_week=0,
            time_of_day="20:00",
            starts_at=timezone.now(),
            created_by=self.admin,
            require_validated_proof=True,
            discord_require_rank_screenshot=True,
        )
        first = self.make_event(
            event_repeater=repeater,
            require_validated_proof=True,
            discord_require_rank_screenshot=True,
        )
        second = self.make_event(
            event_repeater=repeater,
            require_validated_proof=True,
            discord_require_rank_screenshot=True,
        )
        first.require_validated_proof = False
        first.save()
        second.refresh_from_db()
        repeater.refresh_from_db()
        self.assertTrue(second.require_validated_proof)
        self.assertTrue(repeater.require_validated_proof)
        user, _ = self.member("previous")
        self.assertNotIn("proof_missing", evaluate_signup(first, user).codes)
        self.assertIn("proof_missing", evaluate_signup(second, user).codes)


class NeedsMmrVerificationTests(ProofTestCase):
    def test_reads_org_max_age(self) -> None:
        user, _ = self.member("active")
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        org_user.has_active_dota_mmr = True
        org_user.dota_mmr_last_verified = timezone.now() - timedelta(days=20)
        org_user.save()
        self.assertFalse(org_user.needs_mmr_verification)
        OrgEventDefaults.objects.update_or_create(
            organization=self.org, defaults={"proof_max_age_days": 14}
        )
        org_user = OrgUser.objects.select_related("organization").get(pk=org_user.pk)
        self.assertTrue(org_user.needs_mmr_verification)
