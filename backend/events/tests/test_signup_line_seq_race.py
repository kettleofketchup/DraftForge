import threading
import time
from datetime import timedelta
from unittest import mock

from django.db import OperationalError, close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone as tz

from app.models import CustomUser
from events.constants import EventState, SignupStatus
from events.models import Event, EventSignup
from events.signups import line
from events.signups.lifecycle import (
    cancel_signup,
    create_tentative_signup,
    decline_signup,
    process_rsvp,
)
from events.tests.actors import SYSTEM
from org.models import Organization


class SignupLineSeqTransactionTests(TransactionTestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Race Line Org")
        self.users = [
            CustomUser.objects.create_user(username=f"race_line_{i}", password="x")
            for i in range(4)
        ]
        self.event = Event.objects.create(
            organization=self.org,
            name="Race Line Event",
            scheduled_at=tz.now() + timedelta(days=1),
            state=EventState.SIGNUPS_OPEN,
            max_players=1,
        )

    def test_stamp_inside_atomic_at_every_create_site(self) -> None:
        records: list[tuple[str, bool]] = []
        real = line.next_line_seq
        site = ""

        def wrapper(event: Event) -> int:
            records.append((site, connection.in_atomic_block))
            return real(event)

        self.assertFalse(connection.in_atomic_block)
        with mock.patch("events.signups.line.next_line_seq", side_effect=wrapper):
            site = "process_rsvp_seated"
            seated = process_rsvp(self.event, self.users[0], actor=SYSTEM)
            site = "process_rsvp_waitlisted"
            waitlisted = process_rsvp(self.event, self.users[1], actor=SYSTEM)
            site = "create_tentative_signup"
            create_tentative_signup(self.event, self.users[2], actor=SYSTEM)
            site = "decline_signup"
            decline_signup(self.event, self.users[3], actor=SYSTEM)

        self.assertEqual(seated.status, SignupStatus.RSVP)
        self.assertEqual(waitlisted.status, SignupStatus.WAITLISTED)
        self.assertEqual(
            [name for name, _ in records],
            [
                "process_rsvp_seated",
                "process_rsvp_waitlisted",
                "create_tentative_signup",
                "decline_signup",
            ],
        )
        self.assertTrue(all(in_atomic for _, in_atomic in records), records)

    def test_writes_take_the_write_lock_up_front(self) -> None:
        """line_seq has no unique constraint; BEGIN IMMEDIATE is what serializes stamps."""
        self.assertEqual(connection.vendor, "sqlite")
        self.assertEqual(
            connection.settings_dict["OPTIONS"]["transaction_mode"], "IMMEDIATE"
        )

    def test_concurrent_rsvp_seqs(self) -> None:
        """Smoke only: retries serialize the writers; the atomic test is the proof."""
        self.event.max_players = 10
        self.event.save()
        barrier = threading.Barrier(2)
        seqs: list[int] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(user: CustomUser) -> None:
            try:
                barrier.wait(timeout=5)
                for attempt in range(1, 21):
                    try:
                        signup: EventSignup = process_rsvp(
                            self.event, user, actor=SYSTEM
                        )
                        break
                    except OperationalError:
                        time.sleep(0.05 * attempt)
                else:
                    raise RuntimeError("process_rsvp kept failing")
                with lock:
                    seqs.append(signup.line_seq)
            except BaseException as exc:
                with lock:
                    errors.append(exc)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=worker, args=(u,)) for u in self.users[:2]]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(sorted(seqs), [1, 2])
        self.assertEqual(
            sorted(
                EventSignup.objects.filter(event=self.event).values_list(
                    "line_seq", flat=True
                )
            ),
            [1, 2],
        )

    def test_resign_up_race_distinct_seq(self) -> None:
        self.event.max_players = 10
        self.event.save()
        racers = self.users[:2]
        original_pks: set[int] = set()
        for user in racers:
            signup = process_rsvp(self.event, user, actor=SYSTEM)
            cancel_signup(signup, actor=SYSTEM)
            original_pks.add(signup.pk)
        barrier = threading.Barrier(2)
        results: list[tuple[int, int]] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(user: CustomUser) -> None:
            try:
                barrier.wait(timeout=5)
                for attempt in range(1, 21):
                    try:
                        signup = process_rsvp(self.event, user, actor=SYSTEM)
                        break
                    except OperationalError:
                        time.sleep(0.05 * attempt)
                else:
                    raise RuntimeError("process_rsvp kept failing")
                with lock:
                    results.append((signup.pk, signup.line_seq))
            except BaseException as exc:
                with lock:
                    errors.append(exc)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=worker, args=(u,)) for u in racers]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual({pk for pk, _ in results}, original_pks)
        self.assertEqual(sorted(seq for _, seq in results), [3, 4])
        self.assertEqual(EventSignup.objects.filter(event=self.event).count(), 2)
        self.assertEqual(
            sorted(
                EventSignup.objects.filter(event=self.event).values_list(
                    "line_seq", flat=True
                )
            ),
            [3, 4],
        )

    def test_switch_to_maybe_race_distinct_seq(self) -> None:
        self.event.max_players = 10
        self.event.save()
        racers = self.users[:2]
        original_pks = {
            process_rsvp(self.event, user, actor=SYSTEM).pk for user in racers
        }
        barrier = threading.Barrier(2)
        results: list[tuple[int, int]] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(user: CustomUser) -> None:
            try:
                barrier.wait(timeout=5)
                for attempt in range(1, 21):
                    try:
                        signup = create_tentative_signup(self.event, user, actor=SYSTEM)
                        break
                    except OperationalError:
                        time.sleep(0.05 * attempt)
                else:
                    raise RuntimeError("create_tentative_signup kept failing")
                with lock:
                    results.append((signup.pk, signup.line_seq))
            except BaseException as exc:
                with lock:
                    errors.append(exc)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=worker, args=(u,)) for u in racers]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual({pk for pk, _ in results}, original_pks)
        self.assertEqual(sorted(seq for _, seq in results), [3, 4])
        self.assertEqual(
            sorted(
                EventSignup.objects.filter(event=self.event).values_list(
                    "line_seq", flat=True
                )
            ),
            [3, 4],
        )
