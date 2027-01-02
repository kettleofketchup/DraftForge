from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser, GameType
from common.cache_utils import invalidate_obj
from events.eligibility_contract.reasons import (
    EligibilityResult,
    Reason,
    ReasonCode,
    Severity,
)
from events.models import (
    Event,
    EventSignup,
    EventState,
    SignupLedgerEntry,
    SignupStatus,
)
from events.signups.capacity import lock_event
from events.signups.creation import create_main_signup, create_maybe_signup
from events.signups.lifecycle import create_tentative_signup, process_rsvp
from events.tests.actors import SYSTEM
from org.models import Organization


class CreateTentativeSignupTests(TestCase):
    def setUp(self) -> None:
        self.user = CustomUser.objects.create(username="alice")
        self.org = Organization.objects.create(name="Org")
        self.event = Event.objects.create(
            name="Evt",
            organization=self.org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
        )

    def test_creates_tentative_signup(self):
        signup = create_tentative_signup(self.event, self.user, actor=SYSTEM)
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)
        self.assertEqual(signup.user, self.user)

    def test_upgrades_active_signup_to_tentative(self):
        old = EventSignup.objects.create(
            event=self.event, user=self.user, status=SignupStatus.RSVP
        )
        signup = create_tentative_signup(self.event, self.user, actor=SYSTEM)
        self.assertEqual(signup.pk, old.pk)
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)
        self.assertEqual(
            EventSignup.objects.filter(event=self.event, user=self.user).count(), 1
        )

    def test_rejects_duplicate_tentative(self):
        EventSignup.objects.create(
            event=self.event, user=self.user, status=SignupStatus.TENTATIVE
        )
        with self.assertRaises(ValueError):
            create_tentative_signup(self.event, self.user, actor=SYSTEM)

    def test_reuses_cancelled_row(self):
        old = EventSignup.objects.create(
            event=self.event, user=self.user, status=SignupStatus.CANCELLED
        )
        signup = create_tentative_signup(self.event, self.user, actor=SYSTEM)
        self.assertEqual(signup.pk, old.pk)
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)
        self.assertEqual(
            EventSignup.objects.filter(event=self.event, user=self.user).count(), 1
        )

    def test_state_must_be_signups_open(self):
        # EventState has no CLOSED; CANCELLED is the appropriate non-open state.
        self.event.state = EventState.CANCELLED
        self.event.save()
        with self.assertRaises(ValueError):
            create_tentative_signup(self.event, self.user, actor=SYSTEM)

    def test_main_leaf_persists_supplied_result_without_public_policy(self) -> None:
        self.event.state = EventState.ROLL_CALL
        self.event.allow_user_signups = False
        self.event.auto_approve = True
        self.event.save()
        result = EligibilityResult(
            (
                Reason(
                    code=ReasonCode.MMR_UNVERIFIED,
                    severity=Severity.NEEDS_APPROVAL,
                    rule="test-requirement",
                    message="Supplied evaluation",
                ),
            )
        )
        signup = create_main_signup(
            lock_event(self.event),
            self.user,
            existing=None,
            result=result,
            actor=SYSTEM,
        )
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)
        self.assertEqual(signup.eligibility_reasons, result.as_dicts())
        self.assertEqual(SignupLedgerEntry.objects.filter(signup=signup).count(), 1)

    def test_maybe_leaf_needs_no_public_gate_or_evaluation(self) -> None:
        self.event.state = EventState.ROLL_CALL
        self.event.allow_user_signups = False
        self.event.save()
        signup = create_maybe_signup(
            lock_event(self.event), self.user, existing=None, actor=SYSTEM
        )
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)
        self.assertEqual(signup.eligibility_reasons, [])
        self.assertIsNone(signup.eligibility_checked_at)

    def test_creation_invalidates_event_before_one_post_commit_dispatch(self) -> None:
        for create in (process_rsvp, create_tentative_signup):
            with self.subTest(create=create.__name__):
                user = CustomUser.objects.create(username=create.__name__)
                with patch(
                    "common.cache_utils.invalidate_obj", wraps=invalidate_obj
                ) as invalidated:

                    def notify(event: Event) -> None:
                        self.assertIn(
                            event, [call.args[0] for call in invalidated.call_args_list]
                        )

                    with patch(
                        "events.discord.notify_signup_changed", side_effect=notify
                    ) as dispatched:
                        with self.captureOnCommitCallbacks(execute=True):
                            signup = create(self.event, user, actor=SYSTEM)
                            self.assertFalse(dispatched.called)
                        dispatched.assert_called_once_with(self.event)
                self.assertEqual(
                    SignupLedgerEntry.objects.filter(signup=signup).count(), 1
                )

    def test_switch_to_maybe_clears_stored_eligibility(self) -> None:
        self.event.require_steam_id = True
        self.event.auto_approve = True
        self.event.save()
        main = process_rsvp(self.event, self.user, actor=SYSTEM)
        self.assertTrue(main.eligibility_reasons)
        self.assertIsNotNone(main.eligibility_checked_at)

        maybe = create_tentative_signup(self.event, self.user, actor=SYSTEM)

        self.assertEqual(maybe.pk, main.pk)
        maybe.refresh_from_db()
        self.assertEqual(maybe.eligibility_reasons, [])
        self.assertIsNone(maybe.eligibility_checked_at)
        self.assertIsNone(maybe.event_team_id)
        self.assertIsNone(maybe.waitlist_position)

    def test_ledger_snapshots_the_stored_event_not_a_stale_instance(self) -> None:
        Event.objects.filter(pk=self.event.pk).update(name="Renamed")
        signup = create_tentative_signup(self.event, self.user, actor=SYSTEM)
        entry = SignupLedgerEntry.objects.get(signup=signup)
        self.assertEqual(entry.event_snapshot["name"], "Renamed")

    def test_stale_open_instance_does_not_admit_a_cancelled_event(self) -> None:
        Event.objects.filter(pk=self.event.pk).update(state=EventState.CANCELLED)
        with self.assertRaises(ValueError):
            create_tentative_signup(self.event, self.user, actor=SYSTEM)
        self.assertFalse(EventSignup.objects.filter(user=self.user).exists())
