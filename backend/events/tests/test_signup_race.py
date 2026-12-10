import threading
from datetime import timedelta

from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone as tz

from app.models import CustomUser
from events.constants import Commitment, EventState, SignupStatus
from events.models import Event, EventSignup, SignupLedgerEntry
from events.signups.admission import SignupRefused, admit_signup
from events.signups.lifecycle import staff_add_signup
from events.tests.actors import SYSTEM
from org.models import Organization
from user.models import PositionsModel


class StaffAddSignupRaceTest(TransactionTestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(username="race_admin", password="x")
        self.admin.positions = PositionsModel.objects.create()
        self.admin.save()
        self.user = CustomUser.objects.create_user(username="race_user", password="x")
        self.user.positions = PositionsModel.objects.create()
        self.user.save()
        self.org = Organization.objects.create(name="Race Org", owner=self.admin)
        self.event = Event.objects.create(
            organization=self.org,
            name="Race Event",
            scheduled_at=tz.now() + timedelta(days=1),
            state=EventState.ROLL_CALL,
            created_by=self.admin,
            tournament_name="T",
            max_players=10,
        )

    def test_concurrent_staff_add_for_same_user_only_one_succeeds(self):
        results = {"success": 0, "errors": 0}
        lock = threading.Lock()
        barrier = threading.Barrier(
            2
        )  # force actual contention on the unique constraint

        def worker():
            try:
                # Both threads block here until both have arrived, so the inserts
                # race on the unique_event_user_signup constraint.
                barrier.wait(timeout=5)
                staff_add_signup(self.event, self.user, actor=SYSTEM)
                with lock:
                    results["success"] += 1
            except Exception:
                with lock:
                    results["errors"] += 1
            finally:
                close_old_connections()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert results["success"] == 1, results
        assert results["errors"] == 1, results


class PublicSignupRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        self.user = CustomUser.objects.create_user(username="public-race-user")
        self.org = Organization.objects.create(name="Public Race Org", owner=self.user)
        self.event = Event.objects.create(
            organization=self.org,
            name="Public Race Event",
            scheduled_at=tz.now() + timedelta(days=1),
            state=EventState.SIGNUPS_OPEN,
            created_by=self.user,
            auto_approve=True,
            require_steam_id=False,
            require_mmr_verified=False,
            require_profile_complete=False,
        )

    @skipUnlessDBFeature("has_select_for_update")
    def test_event_lock_serializes_public_attempts(self) -> None:
        for intent in Commitment:
            with self.subTest(intent=intent):
                EventSignup.objects.filter(event=self.event).delete()
                before_entries = SignupLedgerEntry.objects.filter(
                    event=self.event
                ).count()
                barrier = threading.Barrier(2)
                guard = threading.Lock()
                results: list[str] = []

                def worker() -> None:
                    try:
                        barrier.wait(timeout=10)
                        admit_signup(self.event, self.user, intent=intent, actor=SYSTEM)
                        outcome = "created"
                    except SignupRefused as error:
                        outcome = ",".join(error.result.codes)
                    except Exception as error:
                        outcome = repr(error)
                    finally:
                        close_old_connections()
                    with guard:
                        results.append(outcome)

                threads = [threading.Thread(target=worker) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=30)
                    self.assertFalse(thread.is_alive())
                self.assertCountEqual(results, ["created", "already_signed_up"])
                self.assertEqual(
                    EventSignup.objects.filter(event=self.event).count(), 1
                )
                self.assertEqual(
                    SignupLedgerEntry.objects.filter(event=self.event).count(),
                    before_entries + 1,
                )
                self.assertEqual(
                    EventSignup.objects.get(event=self.event).status,
                    SignupStatus.TENTATIVE
                    if intent == Commitment.MAYBE
                    else SignupStatus.APPROVED,
                )
