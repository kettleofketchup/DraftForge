import threading
from datetime import timedelta

from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone as tz

from app.models import CustomUser
from events.constants import Commitment, EventState, RosterPlacement, SignupStatus
from events.models import Event, EventSignup
from events.signups.admission import admit_signup
from events.tests.actors import SYSTEM
from org.models import Organization


class LastSeatRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create_user(username="placement-race-owner")
        self.users = [
            CustomUser.objects.create_user(username=f"placement-race-{i}")
            for i in range(2)
        ]
        org = Organization.objects.create(name="Placement Race Org", owner=self.owner)
        self.event = Event.objects.create(
            organization=org,
            name="Placement Race Event",
            scheduled_at=tz.now() + timedelta(days=1),
            state=EventState.SIGNUPS_OPEN,
            created_by=self.owner,
            auto_approve=True,
            require_steam_id=False,
            require_mmr_verified=False,
            require_profile_complete=False,
            max_players=1,
        )

    @skipUnlessDBFeature("has_select_for_update")
    def test_two_signups_for_the_last_seat(self) -> None:
        barrier = threading.Barrier(2)
        errors: list[str] = []
        guard = threading.Lock()

        def worker(user: CustomUser) -> None:
            try:
                barrier.wait(timeout=10)
                admit_signup(self.event, user, intent=Commitment.MAIN, actor=SYSTEM)
            except Exception as error:
                with guard:
                    errors.append(repr(error))
            finally:
                close_old_connections()

        threads = [threading.Thread(target=worker, args=(u,)) for u in self.users]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
            self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        rows = EventSignup.objects.filter(event=self.event)
        self.assertCountEqual(
            [(r.status, r.placement) for r in rows],
            [
                (SignupStatus.APPROVED, RosterPlacement.MAIN),
                (SignupStatus.WAITLISTED, RosterPlacement.FILL),
            ],
        )
