from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import TestCase
from django.utils import timezone as tz
from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import EventState, SignupStatus
from events.models import Event, EventSignup
from events.signups.lifecycle import (
    approve_signup,
    cancel_signup,
    process_rsvp,
    staff_add_signup,
)
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from org.models import Organization, OrgUser
from user.models import PositionsModel


class StaffAddSignupTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = CustomUser.objects.create_user(username="staff_a", password="x")
        cls.admin.positions = PositionsModel.objects.create()
        cls.admin.save()
        cls.user = CustomUser.objects.create_user(username="player_a", password="x")
        cls.user.positions = PositionsModel.objects.create()
        cls.user.save()
        cls.org = Organization.objects.create(name="StaffAdd Org", owner=cls.admin)

    def _make_event(self, state):
        return Event.objects.create(
            organization=self.org,
            name=f"Test {state}",
            scheduled_at=tz.now() + timedelta(days=1),
            state=state,
            created_by=self.admin,
            tournament_name="T",
            max_players=10,
        )

    def test_staff_add_succeeds_in_signups_open(self):
        event = self._make_event(EventState.SIGNUPS_OPEN)
        signup = staff_add_signup(event, self.user, actor=SYSTEM)
        assert signup.pk is not None
        assert signup.event_id == event.pk

    def test_staff_add_succeeds_in_roll_call(self):
        event = self._make_event(EventState.ROLL_CALL)
        signup = staff_add_signup(event, self.user, actor=SYSTEM)
        assert signup.pk is not None

    def test_staff_add_rejects_other_states(self):
        for state in (
            EventState.UPCOMING,
            EventState.IN_PROGRESS,
            EventState.COMPLETED,
            EventState.CANCELLED,
        ):
            event = self._make_event(state)
            with self.assertRaises(ValueError):
                staff_add_signup(event, self.user, actor=SYSTEM)

    def test_process_rsvp_still_rejects_roll_call(self):
        """Regression: public path stays locked during roll call."""
        event = self._make_event(EventState.ROLL_CALL)
        with self.assertRaises(ValueError):
            process_rsvp(event, self.user, actor=SYSTEM)

    def test_process_rsvp_still_rejects_other_states(self):
        for state in (
            EventState.UPCOMING,
            EventState.IN_PROGRESS,
            EventState.COMPLETED,
            EventState.CANCELLED,
        ):
            event = self._make_event(state)
            with self.assertRaises(ValueError):
                process_rsvp(event, self.user, actor=SYSTEM)

    def test_process_rsvp_stale_open_instance_does_not_admit_a_closed_event(
        self,
    ) -> None:
        event = self._make_event(EventState.SIGNUPS_OPEN)
        Event.objects.filter(pk=event.pk).update(state=EventState.CANCELLED)
        with self.assertRaises(ValueError):
            process_rsvp(event, self.user, actor=SYSTEM)
        self.assertFalse(EventSignup.objects.filter(user=self.user).exists())

    @patch("events.signups.creation.invalidate_after_commit")
    def test_staff_add_invalidates_cache(self, mock_invalidate: Mock) -> None:
        event = self._make_event(EventState.ROLL_CALL)
        staff_add_signup(event, self.user, actor=SYSTEM)
        mock_invalidate.assert_called_with(event)

    def test_staff_add_waitlists_when_at_capacity(self):
        event = self._make_event(EventState.ROLL_CALL)
        event.max_players = 1
        event.save()
        # Pre-fill capacity with another user
        other = CustomUser.objects.create_user(username="other", password="x")
        other.positions = PositionsModel.objects.create()
        other.save()
        EventSignup.objects.create(
            event=event,
            user=other,
            status=SignupStatus.APPROVED,
        )
        signup = staff_add_signup(event, self.user, actor=SYSTEM)
        assert signup.status == SignupStatus.WAITLISTED
        assert signup.waitlist_position == 1

    def test_staff_add_rejects_duplicate_active_signup(self):
        event = self._make_event(EventState.ROLL_CALL)
        EventSignup.objects.create(
            event=event,
            user=self.user,
            status=SignupStatus.APPROVED,
        )
        with self.assertRaises(ValueError):
            staff_add_signup(event, self.user, actor=SYSTEM)

    def test_staff_add_failure_rolls_back_org_membership(self):
        event = self._make_event(EventState.ROLL_CALL)
        self.assertFalse(
            OrgUser.objects.filter(user=self.user, organization=self.org).exists()
        )
        with (
            patch(
                "events.signups.lifecycle._create_signup",
                side_effect=ValueError("boom"),
            ),
            self.assertRaises(ValueError),
        ):
            staff_add_signup(event, self.user, actor=SYSTEM)
        self.assertFalse(
            OrgUser.objects.filter(user=self.user, organization=self.org).exists()
        )

    def test_staff_add_re_rsvps_after_cancellation(self):
        """Cancelled signups can be staff-added again (covers _create_signup re-RSVP branch)."""
        event = self._make_event(EventState.ROLL_CALL)
        cancelled = EventSignup.objects.create(
            event=event,
            user=self.user,
            status=SignupStatus.CANCELLED,
        )
        signup = staff_add_signup(event, self.user, actor=SYSTEM)
        assert signup.pk == cancelled.pk
        assert signup.status != SignupStatus.CANCELLED

    def test_staff_add_auto_confirm_during_roll_call(self):
        """Auto-confirm + roll_call_enabled=False adds the user to the tournament."""
        event = self._make_event(EventState.ROLL_CALL)
        event.auto_approve = True
        event.auto_confirm = True
        event.roll_call_enabled = False
        # Avoid require_* gates so check_requirements returns True
        event.require_steam_id = False
        event.require_mmr_verified = False
        event.require_profile_complete = False
        event.save()
        signup = staff_add_signup(event, self.user, actor=SYSTEM)
        assert signup.status == SignupStatus.CONFIRMED

    @patch("events.signups.creation.invalidate_after_commit")
    def test_process_rsvp_still_invalidates_cache(self, mock_invalidate: Mock) -> None:
        """Regression guard: extracting _create_signup must not drop the public-path invalidation."""
        event = self._make_event(EventState.SIGNUPS_OPEN)
        process_rsvp(event, self.user, actor=SYSTEM)
        mock_invalidate.assert_called_with(event)


@patch("events.discord.notify_signup_changed")
class PendingEligibilityReasonsTests(EventTestCase):
    def test_pending_signup_stores_reasons_and_approve_clears(
        self, _notify: object
    ) -> None:
        ev = self.make_event(require_steam_id=True)
        signup = process_rsvp(ev, self.make_user(), actor=SYSTEM)
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)
        signup.refresh_from_db()
        self.assertEqual(
            [r["code"] for r in signup.eligibility_reasons], ["steam_id_missing"]
        )
        self.assertEqual(signup.eligibility_reasons[0]["rule"], "require-steam-id")
        self.assertIsNotNone(signup.eligibility_checked_at)

        approve_signup(signup, actor=SYSTEM)
        signup.refresh_from_db()
        self.assertEqual(signup.status, SignupStatus.APPROVED)
        self.assertEqual(signup.eligibility_reasons, [])
        self.assertEqual(signup.unmet_requirements, [])
        self.assertIsNone(signup.eligibility_checked_at)

    def test_promotion_to_pending_stores_reasons(self, _notify: object) -> None:
        ev = self.make_event(require_steam_id=True, max_players=1)
        holder = process_rsvp(
            ev, self.make_user(steamid=76561198000008181), actor=SYSTEM
        )
        waiting = process_rsvp(ev, self.make_user(), actor=SYSTEM)
        self.assertEqual(waiting.status, SignupStatus.WAITLISTED)
        cancel_signup(holder, actor=SYSTEM)
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, SignupStatus.PENDING_APPROVAL)
        self.assertEqual(
            [r["code"] for r in waiting.eligibility_reasons], ["steam_id_missing"]
        )
        self.assertIsNotNone(waiting.eligibility_checked_at)

    def test_eligible_signup_stores_no_reasons(self, _notify: object) -> None:
        signup = process_rsvp(self.make_event(), self.make_user(), actor=SYSTEM)
        signup.refresh_from_db()
        self.assertEqual(signup.eligibility_reasons, [])


@patch("events.discord.notify_signup_changed")
class RecheckSignupEndpointTests(EventTestCase):
    def test_staff_recheck_refreshes_reasons(self, _notify: object) -> None:
        ev = self.make_event(require_steam_id=True)
        user = self.make_user()
        signup = process_rsvp(ev, user, actor=SYSTEM)
        user.steamid = 76561198000009191
        user.save()
        api = APIClient()
        api.force_authenticate(self.admin)
        resp = api.post(f"/api/events/signups/{signup.pk}/recheck/")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["eligibility_reasons"], [])
        signup.refresh_from_db()
        self.assertEqual(signup.eligibility_reasons, [])
        self.assertEqual(signup.unmet_requirements, [])
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)

    def test_recheck_restores_missing_reasons(self, _notify: object) -> None:
        ev = self.make_event(require_steam_id=True)
        signup = process_rsvp(ev, self.make_user(), actor=SYSTEM)
        EventSignup.objects.filter(pk=signup.pk).update(eligibility_reasons=[])
        api = APIClient()
        api.force_authenticate(self.admin)
        resp = api.post(f"/api/events/signups/{signup.pk}/recheck/")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            [r["code"] for r in resp.json()["eligibility_reasons"]],
            ["steam_id_missing"],
        )

    def test_non_staff_cannot_recheck(self, _notify: object) -> None:
        ev = self.make_event(require_steam_id=True)
        owner = self.make_user()
        signup = process_rsvp(ev, owner, actor=SYSTEM)
        api = APIClient()
        api.force_authenticate(owner)
        resp = api.post(f"/api/events/signups/{signup.pk}/recheck/")
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(OrgUser.objects.filter(user=owner).exists())
