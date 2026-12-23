"""RSVP restrictions through the single admission choke point (#506)."""

from __future__ import annotations

import itertools
from datetime import timedelta

from django.utils import timezone

from app.models import CustomUser
from events.constants import Commitment, RestrictedMemberPolicy, SignupStatus
from events.discord.handlers import handle_signup_button, handle_tentative_button
from events.eligibility import evaluate_signup
from events.eligibility.context import MembershipFacts
from events.eligibility.store import refresh_unmet_requirements
from events.eligibility_contract.reasons import ReasonCode, Severity
from events.models import Event, EventSignup
from events.signups import admission
from events.signups.lifecycle import (
    create_tentative_signup,
    process_rsvp,
    staff_add_signup,
)
from events.signups.transfer import _member_safe_reasons
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from org.models import MemberRsvpRestriction, OrgUser

_discord_ids = itertools.count(706100000000000000)


class RestrictionAdmissionTests(EventTestCase):
    def restricted(self, **fields: object) -> CustomUser:
        user = self.make_user()
        MemberRsvpRestriction.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org),
            reason="Repeated late cancels",
            created_by=self.admin,
            **fields,
        )
        return user

    def attempt(self, event: Event, user: CustomUser, intent: Commitment) -> None:
        if intent == Commitment.MAYBE:
            create_tentative_signup(event, user, actor=SYSTEM)
        else:
            process_rsvp(event, user, actor=SYSTEM)

    def test_policy_matrix(self) -> None:
        refused = {
            (RestrictedMemberPolicy.MAYBE_ONLY, Commitment.MAIN),
            (RestrictedMemberPolicy.BLOCK, Commitment.MAIN),
            (RestrictedMemberPolicy.BLOCK, Commitment.MAYBE),
        }
        for policy, intent, handling in itertools.product(
            RestrictedMemberPolicy, Commitment, ("pending_approval", "refuse")
        ):
            with self.subTest(policy=policy, intent=intent, handling=handling):
                event = self.make_event(
                    restricted_member_policy=policy,
                    ineligible_signup_handling=handling,
                )
                user = self.restricted()
                if (policy, intent) in refused:
                    with self.assertRaises(admission.SignupRefused) as caught:
                        self.attempt(event, user, intent)
                    reason = caught.exception.result.reasons[0]
                    self.assertEqual(caught.exception.result.codes, ["rsvp_restricted"])
                    self.assertEqual(reason.severity, Severity.BLOCK)
                    self.assertNotIn("late cancels", reason.message)
                    self.assertFalse(
                        EventSignup.objects.filter(event=event, user=user).exists()
                    )
                else:
                    self.attempt(event, user, intent)
                    self.assertTrue(
                        EventSignup.objects.filter(event=event, user=user).exists()
                    )

    def test_maybe_only_offers_sign_up_as_maybe_first(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY
        )
        user = self.restricted()
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        reason = caught.exception.result.reasons[0]
        self.assertEqual(reason.rule, "rsvp-restricted-maybe-only")
        self.assertEqual(reason.fixes[0].kind, "sign_up_maybe")
        self.assertIsNone(reason.fixes[0].url)
        self.assertEqual(reason.params, {"policy": "maybe_only", "expires_at": None})

        create_tentative_signup(event, user, actor=SYSTEM)
        signup = EventSignup.objects.get(event=event, user=user)
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)

    def test_block_offers_no_maybe(self) -> None:
        event = self.make_event(restricted_member_policy=RestrictedMemberPolicy.BLOCK)
        user = self.restricted()
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        reason = caught.exception.result.reasons[0]
        self.assertEqual(reason.rule, "rsvp-restricted-block")
        self.assertNotIn("sign_up_maybe", [f.kind for f in reason.fixes])

    def test_maybe_fix_dropped_when_maybe_would_also_be_refused(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY,
            ineligible_signup_handling="refuse",
            require_steam_id=True,
        )
        user = self.restricted()
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        result = caught.exception.result
        self.assertIn("rsvp_restricted", result.codes)
        kinds = [f.kind for r in result.reasons for f in r.fixes]
        self.assertNotIn("sign_up_maybe", kinds)
        for reason in result.reasons:
            self.assertEqual(reason.fix, reason.fixes[0] if reason.fixes else None)

    def test_membership_refusal_precedes_and_suppresses_maybe_fix(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY,
            membership_requirement="discord_guild",
        )
        user = self.restricted()
        decision = admission.decide_signup(
            event,
            user,
            intent=Commitment.MAIN,
            existing=None,
            membership=MembershipFacts(in_guild=False),
        )
        result = decision.result
        self.assertFalse(decision.admissible)
        self.assertEqual(result.codes, ["not_a_member", "rsvp_restricted"])
        self.assertEqual(result.blocking[0].code, ReasonCode.NOT_A_MEMBER)
        kinds = [f.kind for r in result.reasons for f in r.fixes]
        self.assertNotIn("sign_up_maybe", kinds)

        maybe = admission.decide_signup(
            event,
            user,
            intent=Commitment.MAYBE,
            existing=None,
            membership=MembershipFacts(in_guild=False),
        )
        self.assertFalse(maybe.admissible)
        self.assertEqual(maybe.result.codes, ["not_a_member"])

    def test_message_names_the_expiry(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY
        )
        expires = timezone.now() + timedelta(days=30)
        user = self.restricted(expires_at=expires)
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        reason = caught.exception.result.reasons[0]
        self.assertIn(" until ", reason.message)
        self.assertIsNotNone(reason.params["expires_at"])

    def test_expired_or_lifted_restriction_no_longer_applies(self) -> None:
        event = self.make_event(restricted_member_policy=RestrictedMemberPolicy.BLOCK)
        for fields in (
            {"expires_at": timezone.now() - timedelta(minutes=1)},
            {"lifted_at": timezone.now(), "lifted_by": self.admin},
        ):
            with self.subTest(fields=list(fields)):
                user = self.restricted(**fields)
                process_rsvp(event, user, actor=SYSTEM)
                self.assertTrue(
                    EventSignup.objects.filter(event=event, user=user).exists()
                )

    def test_ignore_is_the_default_and_has_no_effect(self) -> None:
        event = self.make_event()
        self.assertEqual(event.restricted_member_policy, RestrictedMemberPolicy.IGNORE)
        user = self.restricted()
        process_rsvp(event, user, actor=SYSTEM)
        signup = EventSignup.objects.get(event=event, user=user)
        self.assertEqual(signup.unmet_requirements, [])

    def test_unrestricted_member_is_unaffected(self) -> None:
        event = self.make_event(restricted_member_policy=RestrictedMemberPolicy.BLOCK)
        user = self.make_user()
        process_rsvp(event, user, actor=SYSTEM)
        self.assertTrue(EventSignup.objects.filter(event=event, user=user).exists())

    def test_staff_placement_is_not_restricted(self) -> None:
        event = self.make_event(restricted_member_policy=RestrictedMemberPolicy.BLOCK)
        user = self.restricted()
        signup = staff_add_signup(
            event,
            user,
            actor=SYSTEM,
            acknowledged_codes=["rsvp_restricted"],
            reason="Cleared by staff",
        )
        self.assertNotIn("rsvp_restricted", signup.unmet_requirements)
        self.assertEqual(
            evaluate_signup(event, user, for_staff_placement=True).codes, []
        )

    def test_existing_main_signup_is_untouched(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY
        )
        user = self.make_user()
        process_rsvp(event, user, actor=SYSTEM)
        before = EventSignup.objects.get(event=event, user=user)
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        MemberRsvpRestriction.objects.create(org_user=org_user, reason="x")
        refresh_unmet_requirements(org_user)
        after = EventSignup.objects.get(pk=before.pk)
        self.assertEqual(
            (after.status, after.commitment, after.unmet_requirements),
            (before.status, before.commitment, before.unmet_requirements),
        )

    def test_repeat_sign_up_answers_already_signed_up_without_maybe(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY
        )
        user = self.make_user()
        process_rsvp(event, user, actor=SYSTEM)
        MemberRsvpRestriction.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org),
            reason="x",
        )
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        self.assertEqual(caught.exception.result.codes, ["already_signed_up"])

    def test_tentative_member_upgrading_is_refused_without_maybe_fix(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY
        )
        user = self.restricted()
        create_tentative_signup(event, user, actor=SYSTEM)
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        reason = caught.exception.result.reasons[0]
        self.assertEqual(reason.code, ReasonCode.RSVP_RESTRICTED)
        self.assertNotIn("sign_up_maybe", [f.kind for f in reason.fixes])
        self.assertIsNotNone(reason.fix)
        self.assertEqual(reason.fix, reason.fixes[0])
        signup = EventSignup.objects.get(event=event, user=user)
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)

    def test_transfer_reasons_hide_the_restriction(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY
        )
        user = self.restricted()
        result = evaluate_signup(event, user, intent=Commitment.MAIN)
        shown = _member_safe_reasons(result)
        self.assertEqual([r["code"] for r in shown], ["recipient_ineligible"])


class RestrictionDiscordTests(EventTestCase):
    def setUp(self) -> None:
        self.event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY,
            game_type=2,
        )
        self.user = self.make_user()
        self.user.discordId = str(next(_discord_ids))
        self.user.save()
        MemberRsvpRestriction.objects.create(
            org_user=OrgUser.objects.get(user=self.user, organization=self.org),
            reason="x",
        )

    def test_sign_up_button_is_refused_with_maybe_fix(self) -> None:
        result = handle_signup_button(self.event.pk, self.user.discordId)
        self.assertEqual(result["action"], "refused")
        reason = result["reasons"][0]
        self.assertEqual(reason["code"], "rsvp_restricted")
        self.assertEqual(reason["fixes"][0]["kind"], "sign_up_maybe")
        self.assertFalse(
            EventSignup.objects.filter(event=self.event, user=self.user).exists()
        )

    def test_tentative_button_succeeds(self) -> None:
        result = handle_tentative_button(self.event.pk, self.user.discordId)
        self.assertEqual(result["action"], "tentative")
        self.assertEqual(
            EventSignup.objects.get(event=self.event, user=self.user).status,
            SignupStatus.TENTATIVE,
        )
