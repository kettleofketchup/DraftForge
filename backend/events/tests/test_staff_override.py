"""Staff placement overrides eligibility with a reason (#508)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import (
    ActorRole,
    EventState,
    MembershipRequirement,
    RestrictedMemberPolicy,
    SignupAction,
    SignupCloseMode,
    SignupMeans,
    SignupStatus,
    StaffReasonPolicy,
)
from events.eligibility.store import recheck_signup, refresh_unmet_requirements
from events.models import Event, EventSignup, SignupLedgerEntry
from events.signups.ledger import SignupActor
from events.signups.lifecycle import cancel_signup, process_rsvp, staff_add_signup
from events.signups.overrides import OverrideReasonRequired, OverrideRequired
from events.signups.reinstate import reinstate_signup
from events.tests.base import EventTestCase
from org.models import MemberRsvpRestriction, OrgUser
from org.settings_constants import ALL_CODES, StaffOverridePolicy
from tests.helpers.override_policy import set_org_override_policy


class _PlacementFixtures(EventTestCase):
    def staff(self) -> SignupActor:
        return SignupActor(user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB)

    def member(self, user: CustomUser) -> SignupActor:
        return SignupActor(user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB)

    def outsider(self) -> CustomUser:
        return CustomUser.objects.create_user(
            username=f"outsider_{CustomUser.objects.count()}", password="x"
        )

    def members_only(self, **fields: object) -> Event:
        return self.make_event(
            membership_requirement=MembershipRequirement.ORG_MEMBER, **fields
        )

    def restricted(self) -> CustomUser:
        user = self.make_user()
        MemberRsvpRestriction.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org),
            reason="Late cancels",
            created_by=self.admin,
        )
        return user

    def entry(self, signup: EventSignup) -> SignupLedgerEntry:
        return SignupLedgerEntry.objects.filter(
            signup=signup, action=SignupAction.STAFF_ADDED
        ).latest("pk")

    def codes_refused(self, event: Event, user: CustomUser, **kw: Any) -> list[str]:
        with self.assertRaises(OverrideRequired) as ctx:
            staff_add_signup(event, user, actor=self.staff(), **kw)
        return [v.code for v in ctx.exception.violations]


@patch("events.discord.notify_signup_changed")
class StaffPlacementServiceTests(_PlacementFixtures):
    def test_eligible_member_added_in_one_step(self, _notify: Any) -> None:
        event = self.make_event()
        user = self.make_user()

        signup = staff_add_signup(event, user, actor=self.staff())

        self.assertEqual(signup.status, SignupStatus.APPROVED)
        self.assertTrue(signup.staff_placed)
        entry = self.entry(signup)
        self.assertEqual(entry.rules_overridden, [])
        self.assertEqual(entry.reason, "")

    def test_ineligible_member_needs_confirmation(self, _notify: Any) -> None:
        event = self.members_only()
        user = self.outsider()

        with self.assertRaises(OverrideRequired) as ctx:
            staff_add_signup(event, user, actor=self.staff())

        exc = ctx.exception
        self.assertFalse(exc.blocked)
        [violation] = exc.violations
        self.assertEqual(violation.code, "not_a_member")
        self.assertEqual(violation.category, "eligibility")
        self.assertEqual(violation.rule, "membership-only")
        self.assertFalse(violation.blocking)
        self.assertEqual(violation.message, "Members only")
        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())
        self.assertFalse(OrgUser.objects.filter(user=user).exists())

    def test_acknowledged_without_reason_is_refused(self, _notify: Any) -> None:
        event = self.members_only()
        user = self.outsider()

        with self.assertRaises(OverrideReasonRequired):
            staff_add_signup(
                event,
                user,
                actor=self.staff(),
                acknowledged_codes=["not_a_member"],
                reason="   ",
            )

        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())

    def test_confirmed_override_places_and_records(self, _notify: Any) -> None:
        event = self.members_only()
        user = self.outsider()

        signup = staff_add_signup(
            event,
            user,
            actor=self.staff(),
            acknowledged_codes=["not_a_member"],
            reason="  Guest caster  ",
        )

        self.assertEqual(signup.status, SignupStatus.APPROVED)
        self.assertTrue(signup.staff_placed)
        self.assertTrue(
            OrgUser.objects.filter(user=user, organization=self.org).exists()
        )
        entry = self.entry(signup)
        self.assertEqual(entry.reason, "Guest caster")
        self.assertEqual(entry.rules_overridden, ["not_a_member"])
        self.assertEqual(entry.actor_role, ActorRole.STAFF)
        self.assertEqual(entry.means, SignupMeans.WEB)
        self.assertEqual(entry.actor_user_id, self.admin.pk)

    def test_every_overridden_rule_is_listed(self, _notify: Any) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.BLOCK,
            require_profile_complete=True,
            signup_close_mode=SignupCloseMode.START,
            scheduled_at=timezone.now() - timedelta(minutes=5),
        )
        user = self.restricted()

        codes = self.codes_refused(event, user)

        self.assertIn("profile_incomplete", codes)
        self.assertIn("rsvp_restricted", codes)
        self.assertIn("signup_window_closed", codes)
        self.assertEqual(len(codes), len(set(codes)))

    def test_partial_acknowledgement_prompts_for_the_rest(self, _notify: Any) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.BLOCK,
            require_profile_complete=True,
        )
        user = self.restricted()

        codes = self.codes_refused(
            event, user, acknowledged_codes=["rsvp_restricted"], reason="x"
        )

        self.assertEqual(codes, ["profile_incomplete"])

    def test_eligibility_prompts_under_every_policy(self, _notify: Any) -> None:
        for policy in StaffOverridePolicy.values:
            with self.subTest(policy=policy):
                set_org_override_policy(self.org, policy, list(ALL_CODES))
                with self.assertRaises(OverrideRequired) as ctx:
                    staff_add_signup(
                        self.members_only(), self.outsider(), actor=self.staff()
                    )
                self.assertFalse(ctx.exception.blocked)

    def test_override_reason_satisfies_staff_reason_policy(self, _notify: Any) -> None:
        event = self.members_only(staff_reason_policy=StaffReasonPolicy.PLACEMENTS)

        signup = staff_add_signup(
            event,
            self.outsider(),
            actor=self.staff(),
            acknowledged_codes=["not_a_member"],
            reason="Sub",
        )

        self.assertEqual(self.entry(signup).reason, "Sub")

    def test_placed_member_is_not_held_for_approval(self, _notify: Any) -> None:
        event = self.make_event(require_profile_complete=True)
        user = self.make_user()

        signup = staff_add_signup(
            event,
            user,
            actor=self.staff(),
            acknowledged_codes=["profile_incomplete"],
            reason="Known player",
        )

        self.assertEqual(signup.status, SignupStatus.APPROVED)
        self.assertIn("profile_incomplete", signup.unmet_requirements)

    def test_recheck_does_not_demote(self, _notify: Any) -> None:
        event = self.make_event(require_profile_complete=True)
        user = self.make_user()
        signup = staff_add_signup(
            event,
            user,
            actor=self.staff(),
            acknowledged_codes=["profile_incomplete"],
            reason="Known player",
        )

        recheck_signup(signup)
        refresh_unmet_requirements(
            OrgUser.objects.get(user=user, organization=self.org)
        )

        row = EventSignup.objects.nocache().get(pk=signup.pk)
        self.assertEqual(row.status, SignupStatus.APPROVED)

    def test_waitlist_promotion_does_not_hold_a_placed_member(
        self, _notify: Any
    ) -> None:
        event = self.make_event(require_profile_complete=True, max_players=1)
        holder = self.make_user()
        held = staff_add_signup(
            event,
            holder,
            actor=self.staff(),
            acknowledged_codes=["profile_incomplete"],
            reason="seat",
        )
        placed = staff_add_signup(
            event,
            self.make_user(),
            actor=self.staff(),
            acknowledged_codes=["profile_incomplete"],
            reason="Next in line",
        )
        self.assertEqual(placed.status, SignupStatus.WAITLISTED)

        cancel_signup(held, actor=self.member(holder))

        row = EventSignup.objects.nocache().get(pk=placed.pk)
        self.assertEqual(row.status, SignupStatus.APPROVED)

    def test_self_signup_still_held_after_promotion(self, _notify: Any) -> None:
        event = self.make_event(require_profile_complete=True, max_players=1)
        holder = self.make_user()
        held = staff_add_signup(
            event,
            holder,
            actor=self.staff(),
            acknowledged_codes=["profile_incomplete"],
            reason="seat",
        )
        waiting = self.make_user()
        own = process_rsvp(event, waiting, actor=self.member(waiting))
        self.assertFalse(own.staff_placed)

        cancel_signup(held, actor=self.member(holder))

        row = EventSignup.objects.nocache().get(pk=own.pk)
        self.assertEqual(row.status, SignupStatus.PENDING_APPROVAL)

    def test_member_signing_up_again_clears_the_placement(self, _notify: Any) -> None:
        event = self.make_event()
        user = self.make_user()
        signup = staff_add_signup(event, user, actor=self.staff())
        cancel_signup(signup, actor=self.member(user))

        again = process_rsvp(event, user, actor=self.member(user))

        self.assertEqual(again.pk, signup.pk)
        self.assertFalse(again.staff_placed)

    def _withdrawn_placement(self) -> tuple[EventSignup, CustomUser]:
        event = self.make_event(require_profile_complete=True)
        user = self.make_user()
        signup = staff_add_signup(
            event,
            user,
            actor=self.staff(),
            acknowledged_codes=["profile_incomplete"],
            reason="Known player",
        )
        cancel_signup(signup, actor=self.member(user))
        return EventSignup.objects.nocache().get(pk=signup.pk), user

    def test_staff_reinstate_keeps_the_placement(self, _notify: Any) -> None:
        signup, _user = self._withdrawn_placement()

        back = reinstate_signup(signup, actor=self.staff(), reason="Back in")

        self.assertEqual(back.status, SignupStatus.APPROVED)
        self.assertTrue(back.staff_placed)

    def test_self_reinstate_ends_the_placement(self, _notify: Any) -> None:
        signup, user = self._withdrawn_placement()

        back = reinstate_signup(
            signup, actor=self.member(user), for_staff_placement=False
        )

        self.assertEqual(back.status, SignupStatus.PENDING_APPROVAL)
        self.assertFalse(EventSignup.objects.nocache().get(pk=signup.pk).staff_placed)

    def test_states_follow_the_close_mode(self, _notify: Any) -> None:
        running = self.make_event(
            state=EventState.IN_PROGRESS, signup_close_mode=SignupCloseMode.END
        )
        signup = staff_add_signup(running, self.make_user(), actor=self.staff())
        self.assertEqual(signup.event_id, running.pk)

        for state, mode in (
            (EventState.IN_PROGRESS, SignupCloseMode.ROLL_CALL),
            (EventState.UPCOMING, SignupCloseMode.END),
            (EventState.COMPLETED, SignupCloseMode.END),
        ):
            with self.subTest(state=state, mode=mode):
                event = self.make_event(state=state, signup_close_mode=mode)
                with self.assertRaises(ValueError):
                    staff_add_signup(event, self.make_user(), actor=self.staff())

    def test_duplicate_is_refused_before_overrides(self, _notify: Any) -> None:
        event = self.members_only()
        user = self.outsider()
        EventSignup.objects.create(event=event, user=user, status=SignupStatus.APPROVED)

        with self.assertRaises(ValueError) as ctx:
            staff_add_signup(event, user, actor=self.staff())

        self.assertNotIsInstance(ctx.exception, OverrideRequired)


@patch("events.discord.notify_signup_changed")
class StaffPlacementApiTests(_PlacementFixtures):
    def setUp(self) -> None:
        super().setUp()
        self.client = APIClient()

    def post(
        self, event: Event, body: dict[str, Any], *, as_user: CustomUser
    ) -> Response:
        self.client.force_authenticate(as_user)
        return self.client.post(
            reverse("event-admin-signup", args=[event.pk]), body, format="json"
        )

    def test_409_lists_overridden_rules(self, _notify: Any) -> None:
        event = self.members_only()
        user = self.outsider()

        response = self.post(event, {"user_id": user.pk}, as_user=self.admin)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "override_required")
        self.assertIs(response.data["blocked"], False)
        [violation] = response.data["violations"]
        self.assertEqual(
            {k: violation[k] for k in ("code", "rule", "category", "blocking")},
            {
                "code": "not_a_member",
                "rule": "membership-only",
                "category": "eligibility",
                "blocking": False,
            },
        )
        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())

    def test_400_without_reason(self, _notify: Any) -> None:
        event = self.members_only()
        user = self.outsider()

        response = self.post(
            event,
            {"user_id": user.pk, "acknowledged_codes": ["not_a_member"]},
            as_user=self.admin,
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data, {"code": "override_reason_required"})

    def test_201_with_reason_and_history_shows_it(self, _notify: Any) -> None:
        event = self.members_only()
        user = self.outsider()

        response = self.post(
            event,
            {
                "user_id": user.pk,
                "acknowledged_codes": ["not_a_member"],
                "reason": "Guest caster",
            },
            as_user=self.admin,
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], SignupStatus.APPROVED)
        history = self.client.get(reverse("event-signup-history", args=[event.pk]))
        self.assertEqual(history.status_code, 200)
        [entry] = [
            e
            for e in history.data["results"]
            if e["action"] == SignupAction.STAFF_ADDED
        ]
        self.assertEqual(entry["reason"], "Guest caster")
        self.assertEqual(entry["rules_overridden"], ["not_a_member"])

    def test_eligible_member_201_in_one_step(self, _notify: Any) -> None:
        event = self.make_event()

        response = self.post(
            event, {"user_id": self.make_user().pk}, as_user=self.admin
        )

        self.assertEqual(response.status_code, 201)

    def test_member_cannot_place_or_read_history(self, _notify: Any) -> None:
        event = self.members_only()
        member = self.make_user()

        placed = self.post(
            event,
            {
                "user_id": self.outsider().pk,
                "acknowledged_codes": ["not_a_member"],
                "reason": "x",
            },
            as_user=member,
        )
        history = self.client.get(reverse("event-signup-history", args=[event.pk]))

        self.assertEqual(placed.status_code, 403)
        self.assertIn(history.status_code, (403, 404))
