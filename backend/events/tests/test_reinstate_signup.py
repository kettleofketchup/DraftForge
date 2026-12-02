"""Tests for `events.signups.reinstate.reinstate_signup`.

Covers two distinct behaviors gated on event state:

  1. signups_open  — restore a CANCELLED signup back into the active list
                     (RSVP if there's room, WAITLISTED if the event is full).
                     Must reject anything other than CANCELLED.

  2. roll_call     — restore a CANCELLED or REJECTED signup directly to
                     APPROVED so admins can undo a roll-call rejection
                     without leaving the rollcall page.

  3. anything else — raise ValueError; reinstate is not allowed outside
                     the two states above.

Staff reinstate preserves the recorded line place without bypassing current
signup-open admission requirements; roll call still delegates to void.
"""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone as tz

from app.models import CustomUser
from events.constants import (
    ActorRole,
    EventState,
    SignupAction,
    SignupMeans,
    SignupStatus,
    StaffReasonPolicy,
)
from events.models import Event, EventSignup, SignupLedgerEntry
from events.signups.ledger import SignupActor
from events.signups.lifecycle import cancel_signup, process_rsvp, reject_signup
from events.signups.overrides import StaffReasonRequired
from events.signups.reinstate import reinstate_signup
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from org.models import Organization
from user.models import PositionsModel


class ReinstateSignupTest(TestCase):
    """Reinstate per state: signups_open and roll_call differ, other states raise."""

    def setUp(self):
        self.org = Organization.objects.create(name="Reinstate Org")
        self.user = CustomUser.objects.create(
            username="reinstate_user",
            positions=PositionsModel.objects.create(),
        )

    def _make_event(self, *, state, max_players=None):
        return Event.objects.create(
            name=f"Event ({state})",
            organization=self.org,
            scheduled_at=tz.now() + timedelta(days=1),
            timezone="UTC",
            roll_call_enabled=False,
            state=state,
            max_players=max_players,
        )

    def _make_signup(self, event, *, status, user=None):
        return EventSignup.objects.create(
            event=event,
            user=user or self.user,
            status=status,
        )

    # ---- roll_call branch -------------------------------------------------

    @patch("events.discord.notify_signup_changed")
    def test_roll_call_rejected_to_approved(self, _notify):
        """Rejected → Approved during roll_call (the rollcall 'Restore' flow)."""
        event = self._make_event(state=EventState.ROLL_CALL)
        signup = self._make_signup(event, status=SignupStatus.REJECTED)

        result = reinstate_signup(signup, actor=SYSTEM)

        self.assertEqual(result.status, SignupStatus.APPROVED)
        self.assertIsNone(result.waitlist_position)

    @patch("events.discord.notify_signup_changed")
    def test_roll_call_cancelled_to_approved(self, _notify):
        """Cancelled → Approved during roll_call (admin-removed player restored)."""
        event = self._make_event(state=EventState.ROLL_CALL)
        signup = self._make_signup(event, status=SignupStatus.CANCELLED)

        result = reinstate_signup(signup, actor=SYSTEM)

        self.assertEqual(result.status, SignupStatus.APPROVED)
        self.assertIsNone(result.waitlist_position)

    @patch("events.discord.notify_signup_changed")
    def test_roll_call_rejects_non_terminal_signup(self, _notify):
        """During roll_call, only REJECTED/CANCELLED can be reinstated.

        Reinstating an APPROVED or CONFIRMED signup should raise — the admin
        meant to do something else (unconfirm, confirm) and we shouldn't
        silently rewrite state.
        """
        event = self._make_event(state=EventState.ROLL_CALL)
        signup = self._make_signup(event, status=SignupStatus.APPROVED)

        with self.assertRaisesRegex(
            ValueError, "Only removed or rejected signups can be reinstated"
        ):
            reinstate_signup(signup, actor=SYSTEM)

    # ---- signups_open branch ----------------------------------------------

    @patch("events.discord.notify_signup_changed")
    def test_signups_open_cancelled_to_rsvp_when_room(self, _notify):
        """Cancelled → RSVP in signups_open with capacity available."""
        event = self._make_event(state=EventState.SIGNUPS_OPEN, max_players=10)
        signup = self._make_signup(event, status=SignupStatus.CANCELLED)

        result = reinstate_signup(signup, actor=SYSTEM)

        self.assertEqual(result.status, SignupStatus.RSVP)
        self.assertIsNone(result.waitlist_position)

    @patch("events.discord.notify_signup_changed")
    def test_signups_open_cancelled_to_waitlisted_when_full(self, _notify):
        """Cancelled → Waitlisted when active signup count is at max_players."""
        event = self._make_event(state=EventState.SIGNUPS_OPEN, max_players=2)
        # Fill the event with two active signups.
        u1 = CustomUser.objects.create(
            username="rsvp_a", positions=PositionsModel.objects.create()
        )
        u2 = CustomUser.objects.create(
            username="rsvp_b", positions=PositionsModel.objects.create()
        )
        self._make_signup(event, status=SignupStatus.RSVP, user=u1)
        self._make_signup(event, status=SignupStatus.RSVP, user=u2)
        signup = self._make_signup(event, status=SignupStatus.CANCELLED)

        result = reinstate_signup(signup, actor=SYSTEM)

        self.assertEqual(result.status, SignupStatus.WAITLISTED)
        # First slot in the waitlist (no one ahead).
        self.assertEqual(result.waitlist_position, 1)

    @patch("events.discord.notify_signup_changed")
    def test_signups_open_rejected_raises(self, _notify):
        """During signups_open, only CANCELLED is reinstatable; REJECTED is terminal."""
        event = self._make_event(state=EventState.SIGNUPS_OPEN)
        signup = self._make_signup(event, status=SignupStatus.REJECTED)

        with self.assertRaisesRegex(
            ValueError, "Only cancelled signups can be reinstated"
        ):
            reinstate_signup(signup, actor=SYSTEM)

    # ---- other states all reject -----------------------------------------

    @patch("events.discord.notify_signup_changed")
    def test_upcoming_state_raises(self, _notify):
        event = self._make_event(state=EventState.UPCOMING)
        signup = self._make_signup(event, status=SignupStatus.CANCELLED)

        with self.assertRaisesRegex(ValueError, "not accepting signups"):
            reinstate_signup(signup, actor=SYSTEM)

    @patch("events.discord.notify_signup_changed")
    def test_in_progress_state_raises(self, _notify):
        event = self._make_event(state=EventState.IN_PROGRESS)
        signup = self._make_signup(event, status=SignupStatus.CANCELLED)

        with self.assertRaisesRegex(ValueError, "not accepting signups"):
            reinstate_signup(signup, actor=SYSTEM)

    @patch("events.discord.notify_signup_changed")
    def test_completed_state_raises(self, _notify):
        event = self._make_event(state=EventState.COMPLETED)
        signup = self._make_signup(event, status=SignupStatus.CANCELLED)

        with self.assertRaisesRegex(ValueError, "not accepting signups"):
            reinstate_signup(signup, actor=SYSTEM)

    # ---- withdrawal history ----------------------------------------------

    def _actions(self, signup: EventSignup) -> list[str]:
        return list(
            SignupLedgerEntry.objects.filter(signup=signup)
            .order_by("pk")
            .values_list("action", flat=True)
        )

    @patch("events.discord.notify_signup_changed")
    def test_signups_open_rejected_with_history_reinstate_still_refused(
        self, _notify: object
    ) -> None:
        event = self._make_event(state=EventState.SIGNUPS_OPEN, max_players=10)
        signup = process_rsvp(event, self.user, actor=SYSTEM)
        reject_signup(signup, actor=SYSTEM)
        signup.refresh_from_db()

        with self.assertRaisesRegex(
            ValueError, "Only cancelled signups can be reinstated"
        ):
            reinstate_signup(signup, actor=SYSTEM)

        self.assertNotIn(SignupAction.VOIDED_WITHDRAWAL, self._actions(signup))
        signup.refresh_from_db()
        self.assertEqual(signup.status, SignupStatus.REJECTED)

    @patch("events.discord.notify_signup_changed")
    def test_cancelled_with_history_records_reinstatement(
        self, _notify: object
    ) -> None:
        event = self._make_event(state=EventState.SIGNUPS_OPEN, max_players=10)
        signup = process_rsvp(event, self.user, actor=SYSTEM)
        status, seq = signup.status, signup.line_seq
        cancel_signup(signup, actor=SYSTEM)
        signup.refresh_from_db()

        result = reinstate_signup(signup, actor=SYSTEM)

        self.assertEqual(result.status, status)
        self.assertEqual(result.line_seq, seq)
        withdrew = SignupLedgerEntry.objects.get(
            signup=signup, action=SignupAction.WITHDREW
        )
        last = SignupLedgerEntry.objects.filter(signup=signup).latest("pk")
        self.assertEqual(last.action, SignupAction.REINSTATED)
        self.assertEqual(last.caused_by_id, withdrew.pk)
        self.assertNotIn(SignupAction.VOIDED_WITHDRAWAL, self._actions(signup))

    @patch("events.discord.notify_signup_changed")
    def test_member_reinstate_never_delegates(self, _notify: object) -> None:
        event = self._make_event(state=EventState.SIGNUPS_OPEN, max_players=10)
        member = SignupActor(
            user=self.user, role=ActorRole.MEMBER, means=SignupMeans.WEB
        )
        signup = process_rsvp(event, self.user, actor=member)
        cancel_signup(signup, actor=member)
        signup.refresh_from_db()

        reinstate_signup(signup, actor=member, for_staff_placement=False)

        self.assertEqual(self._actions(signup)[-1], SignupAction.REINSTATED)
        self.assertNotIn(SignupAction.VOIDED_WITHDRAWAL, self._actions(signup))


@patch("events.discord.notify_signup_changed")
class RestoreAdmissionTests(EventTestCase):
    def test_history_does_not_bypass_current_requirements(
        self, _notify: object
    ) -> None:
        for auto_confirm in (False, True):
            with self.subTest(auto_confirm=auto_confirm):
                event = self.make_event(
                    auto_confirm=auto_confirm, require_steam_id=True
                )
                member = self.make_user(steamid=76561198000000020)
                signup = process_rsvp(event, member, actor=SYSTEM)
                self.assertIn(
                    signup.status, (SignupStatus.APPROVED, SignupStatus.CONFIRMED)
                )
                seq, signed_up_at = signup.line_seq, signup.signed_up_at
                cancel_signup(signup, actor=SYSTEM)
                member.steamid = None
                member.save(update_fields=["steamid"])

                restored = reinstate_signup(signup, actor=SYSTEM)

                self.assertEqual(restored.status, SignupStatus.PENDING_APPROVAL)
                self.assertIn("steam_id_missing", restored.unmet_requirements)
                self.assertTrue(restored.eligibility_reasons)
                self.assertIsNotNone(restored.eligibility_checked_at)
                self.assertEqual(restored.line_seq, seq)
                self.assertEqual(restored.signed_up_at, signed_up_at)
                entry = SignupLedgerEntry.objects.filter(signup=signup).latest("pk")
                self.assertEqual(entry.action, SignupAction.REINSTATED)
                self.assertEqual(entry.after["status"], SignupStatus.PENDING_APPROVAL)
                self.assertEqual(entry.caused_by.action, SignupAction.WITHDREW)

    def test_history_uses_current_admission_policy(self, _notify: object) -> None:
        event = self.make_event()
        signup = process_rsvp(event, self.make_user(), actor=SYSTEM)
        cancel_signup(signup, actor=SYSTEM)
        Event.objects.filter(pk=event.pk).update(auto_approve=False)

        restored = reinstate_signup(signup, actor=SYSTEM)

        self.assertEqual(restored.status, SignupStatus.RSVP)


@patch("events.discord.notify_signup_changed")
class RestoreReasonPolicyTests(EventTestCase):
    def _withdrawn(self, *, state: str, policy: str) -> EventSignup:
        event = self.make_event(staff_reason_policy=policy)
        signup = process_rsvp(event, self.make_user(), actor=SYSTEM)
        cancel_signup(signup, actor=SYSTEM)
        Event.objects.filter(pk=event.pk).update(state=state)
        return signup

    def test_history_restore_obeys_each_supported_policy(self, _notify: object) -> None:
        actor = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )
        for state in (EventState.SIGNUPS_OPEN, EventState.ROLL_CALL):
            for policy in StaffReasonPolicy:
                with self.subTest(state=state, policy=policy):
                    signup = self._withdrawn(state=state, policy=policy)
                    count = SignupLedgerEntry.objects.filter(signup=signup).count()
                    if policy != StaffReasonPolicy.OPTIONAL:
                        with self.assertRaises(StaffReasonRequired):
                            reinstate_signup(signup, actor=actor, reason="  ")
                        signup.refresh_from_db()
                        self.assertEqual(signup.status, SignupStatus.CANCELLED)
                        self.assertEqual(
                            SignupLedgerEntry.objects.filter(signup=signup).count(),
                            count,
                        )
                    reinstate_signup(
                        signup, actor=actor, reason="  mistaken withdrawal  "
                    )
                    entry = SignupLedgerEntry.objects.filter(signup=signup).latest("pk")
                    self.assertEqual(entry.reason, "mistaken withdrawal")
                    self.assertEqual(entry.caused_by.action, SignupAction.WITHDREW)
                    self.assertEqual(
                        SignupLedgerEntry.objects.filter(signup=signup).count(),
                        count + 1,
                    )

    def test_history_restore_staff_self_is_reason_exempt(self, _notify: object) -> None:
        for state in (EventState.SIGNUPS_OPEN, EventState.ROLL_CALL):
            for policy in StaffReasonPolicy:
                with self.subTest(state=state, policy=policy):
                    signup = self._withdrawn(state=state, policy=policy)
                    actor = SignupActor(
                        user=signup.user, role=ActorRole.STAFF, means=SignupMeans.WEB
                    )

                    restored = reinstate_signup(signup, actor=actor, reason="  ")

                    self.assertEqual(restored.status, SignupStatus.APPROVED)
                    entry = SignupLedgerEntry.objects.filter(signup=signup).latest("pk")
                    self.assertEqual(entry.reason, "")
                    self.assertFalse(entry.on_behalf)

    def test_optional_history_restore_accepts_no_reason(self, _notify: object) -> None:
        actor = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )
        for state in (EventState.SIGNUPS_OPEN, EventState.ROLL_CALL):
            with self.subTest(state=state):
                signup = self._withdrawn(state=state, policy=StaffReasonPolicy.OPTIONAL)

                restored = reinstate_signup(signup, actor=actor)

                self.assertEqual(restored.status, SignupStatus.APPROVED)
                entry = SignupLedgerEntry.objects.filter(signup=signup).latest("pk")
                self.assertEqual(entry.reason, "")
