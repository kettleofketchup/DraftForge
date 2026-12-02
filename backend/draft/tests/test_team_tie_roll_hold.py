"""A shuffle tie roll holds the next captain's clock for TIE_ROLL_HOLD_MS so every viewer sees the dice first."""

from datetime import datetime, timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate

from draft.models import DraftRound
from draft.services.shuffle import TIE_ROLL_HOLD_MS
from draft.services.team_timeout import skip_turn
from draft.tasks import team_tick as teamdraft_tick
from draft.tests.team_fixtures import TimedDraftFixture
from draft.views.team import teamdraft_pause, teamdraft_resume

HOLD = timedelta(milliseconds=TIE_ROLL_HOLD_MS)

# teams[0] and teams[1] share the lowest MMR: after teams[0] picks a 0-MMR player they tie again.
TIED_AFTER_PICK = [1000, 1000, 3000, 4000]
# teams[0] lowest alone; once it is excluded by a timeout, teams[1] and teams[2] tie.
TIED_AFTER_SKIP = [1000, 2000, 2000, 4000]
NO_TIES = [1000, 2000, 3000, 4000]


class NoTickThreadTestCase(TestCase):
    """Picks, skips and resume schedule the real tick broadcaster on commit; keep its thread out of tests."""

    def setUp(self) -> None:
        patcher = patch(
            "draft.tasks.draft_tick.start_tick_broadcaster", return_value=True
        )
        self.start_tick = patcher.start()
        self.addCleanup(patcher.stop)


def _started(fx: TimedDraftFixture, now: datetime | None = None) -> TimedDraftFixture:
    with patch("draft.services.shuffle.roll_until_winner") as roll:
        roll.side_effect = lambda teams: (
            teams[0],
            [[{"team_id": t.id, "roll": 6 - i} for i, t in enumerate(teams)]],
        )
        fx.start(now=now)
    return fx


def _pick_at(
    case: TestCase, fx: TimedDraftFixture, rnd: DraftRound, now: datetime
) -> Response:
    with patch("draft.views.team_picks.timezone.now", return_value=now):
        with case.captureOnCommitCallbacks(execute=True):
            return fx.pick(rnd, fx.staff)


class TieRollHoldAfterPickTests(NoTickThreadTestCase):
    def _pick_first_round(
        self, mmrs: list[int]
    ) -> tuple[TimedDraftFixture, DraftRound, datetime]:
        fx = TimedDraftFixture(style="shuffle", captain_mmrs=mmrs, prefix="hold")
        picked_at = timezone.now()
        _started(fx, now=picked_at)
        response = _pick_at(self, fx, fx.round(1), picked_at)
        self.assertEqual(response.status_code, 201, response.data)
        return fx, fx.round(2), picked_at

    def test_tie_after_pick_starts_next_clock_after_the_hold(self):
        fx, nxt, picked_at = self._pick_first_round(TIED_AFTER_PICK)
        self.assertTrue(nxt.was_tie)
        self.assertEqual(nxt.started_at, picked_at + HOLD)

    def test_tie_event_and_round_started_carry_hold_ms(self):
        fx, nxt, _ = self._pick_first_round(TIED_AFTER_PICK)
        tie = fx.events("tie_roll").filter(payload__pick_number=2).get()
        self.assertEqual(tie.payload["hold_ms"], TIE_ROLL_HOLD_MS)
        started = fx.events("round_started").filter(payload__pick_number=2).get()
        self.assertEqual(started.payload["hold_ms"], TIE_ROLL_HOLD_MS)
        self.assertEqual(started.payload["started_at"], nxt.started_at.isoformat())

    def test_tie_event_hold_until_is_when_the_next_clock_starts(self):
        fx, nxt, _ = self._pick_first_round(TIED_AFTER_PICK)
        tie = fx.events("tie_roll").filter(payload__pick_number=2).get()
        self.assertEqual(tie.payload["hold_until"], nxt.started_at.isoformat())

    def test_pick_response_tie_resolution_carries_hold_until(self):
        fx = TimedDraftFixture(
            style="shuffle", captain_mmrs=TIED_AFTER_PICK, prefix="until"
        )
        _started(fx)
        with self.captureOnCommitCallbacks(execute=True):
            response: Response = fx.pick(fx.round(1), fx.staff)
        self.assertEqual(
            response.data["tie_resolution"]["hold_until"],
            fx.round(2).started_at.isoformat(),
        )

    def test_pick_response_tie_resolution_carries_hold_ms(self):
        fx = TimedDraftFixture(
            style="shuffle", captain_mmrs=TIED_AFTER_PICK, prefix="resp"
        )
        _started(fx)
        with self.captureOnCommitCallbacks(execute=True):
            response: Response = fx.pick(fx.round(1), fx.staff)
        self.assertEqual(response.data["tie_resolution"]["hold_ms"], TIE_ROLL_HOLD_MS)
        self.assertEqual(response.data["tie_resolution"]["pick_number"], 2)

    def test_no_tie_after_pick_starts_next_clock_now(self):
        fx, nxt, picked_at = self._pick_first_round(NO_TIES)
        self.assertFalse(nxt.was_tie)
        self.assertEqual(nxt.started_at, picked_at)
        started = fx.events("round_started").filter(payload__pick_number=2).get()
        self.assertEqual(started.payload["hold_ms"], 0)

    def test_pick_during_hold_uses_no_grace_or_reserve(self):
        fx, nxt, picked_at = self._pick_first_round(TIED_AFTER_PICK)
        response = _pick_at(self, fx, nxt, picked_at + HOLD - timedelta(milliseconds=1))
        self.assertEqual(response.status_code, 201, response.data)
        nxt.refresh_from_db()
        self.assertEqual((nxt.pick_duration_ms, nxt.reserve_used_ms), (0, 0))
        team = fx.team_of(nxt.captain)
        self.assertEqual(team.draft_reserve_ms, fx.options.reserve_time_ms)


class TieAtDraftStartTests(NoTickThreadTestCase):
    """A tie for pick 1 is rolled when the rounds are built; nothing holds the clock for it."""

    def test_first_clock_starts_at_once_with_no_tie_roll_event(self):
        fx = TimedDraftFixture(
            style="shuffle", captain_mmrs=[1000, 1000, 3000, 4000], prefix="first"
        )
        first = fx.round(1)
        self.assertTrue(first.was_tie)
        now = timezone.now()
        with self.captureOnCommitCallbacks(execute=True):
            fx.start(now=now)
        self.assertEqual(fx.round(1).started_at, now)
        self.assertFalse(fx.events("tie_roll").exists())

    def test_stored_tie_data_claims_no_hold(self):
        fx = TimedDraftFixture(
            style="shuffle", captain_mmrs=[1000, 1000, 3000, 4000], prefix="first2"
        )
        data = fx.round(1).tie_roll_data
        self.assertNotIn("hold_ms", data)
        self.assertNotIn("hold_until", data)


class TieRollHoldAfterTimeoutTests(NoTickThreadTestCase):
    def _skip_first_round(
        self, mmrs: list[int]
    ) -> tuple[TimedDraftFixture, DraftRound, datetime]:
        fx = TimedDraftFixture(style="shuffle", captain_mmrs=mmrs, prefix="skip")
        skipped_at = timezone.now()
        _started(fx, now=skipped_at)
        rnd = fx.round(1)
        rnd.timed_out_at = skipped_at
        rnd.save(update_fields=["timed_out_at"])
        with patch("draft.services.team_timeout.timezone.now", return_value=skipped_at):
            with self.captureOnCommitCallbacks(execute=True):
                nxt = skip_turn(fx.draft, rnd)
        nxt.refresh_from_db()
        return fx, nxt, skipped_at

    def test_tie_after_timeout_skip_holds_the_clock(self):
        fx, nxt, skipped_at = self._skip_first_round(TIED_AFTER_SKIP)
        self.assertTrue(nxt.was_tie)
        self.assertIn(nxt.captain, (fx.teams[1].captain, fx.teams[2].captain))
        self.assertEqual(nxt.started_at, skipped_at + HOLD)
        tie = fx.events("tie_roll").filter(payload__pick_number=1).last()
        self.assertEqual(tie.payload["hold_ms"], TIE_ROLL_HOLD_MS)

    def test_tie_after_timeout_skip_carries_hold_until(self):
        fx, nxt, _ = self._skip_first_round(TIED_AFTER_SKIP)
        tie = fx.events("tie_roll").filter(payload__pick_number=1).last()
        self.assertEqual(tie.payload["hold_until"], nxt.started_at.isoformat())

    def test_no_tie_after_timeout_skip_starts_now(self):
        fx, nxt, skipped_at = self._skip_first_round(NO_TIES)
        self.assertFalse(nxt.was_tie)
        self.assertEqual(nxt.started_at, skipped_at)

    def _held_skip(self, prefix: str) -> tuple[TimedDraftFixture, datetime]:
        fx = TimedDraftFixture(
            style="shuffle",
            captain_mmrs=TIED_AFTER_SKIP,
            grace_time_ms=1000,
            reserve_time_ms=1000,
            prefix=prefix,
        )
        _started(fx)
        rnd = fx.round(1)
        rnd.timed_out_at = timezone.now()
        rnd.save(update_fields=["timed_out_at"])
        skipped_at = timezone.now()
        with patch("draft.services.team_timeout.timezone.now", return_value=skipped_at):
            with self.captureOnCommitCallbacks(execute=True):
                skip_turn(fx.draft, rnd)
        return fx, skipped_at

    def _candidate_at(
        self, fx: TimedDraftFixture, now: datetime
    ) -> tuple[int, datetime] | None:
        with patch("draft.tasks.team_tick.timezone.now", return_value=now):
            return teamdraft_tick.read_timeout_candidate(fx.draft.pk)

    def test_timeout_cannot_fire_during_hold(self) -> None:
        fx, skipped_at = self._held_skip("nofire")
        rnd = fx.round(1)
        self.assertTrue(rnd.was_tie)
        self.assertEqual(rnd.started_at, skipped_at + HOLD)
        for offset in (timedelta(seconds=2), HOLD - timedelta(milliseconds=1), HOLD):
            with self.subTest(offset=offset):
                self.assertIsNone(self._candidate_at(fx, skipped_at + offset))
                with patch(
                    "draft.tasks.team_tick.timezone.now",
                    return_value=skipped_at + offset,
                ):
                    self.assertIsNone(teamdraft_tick._check_timeout_sync(fx.draft.pk))
        rnd.refresh_from_db()
        self.assertEqual(rnd.skip_count, 1)
        self.assertIsNone(rnd.timed_out_at)
        self.assertEqual(fx.team_of(rnd.captain).draft_reserve_ms, 1000)
        self.assertFalse(fx.events("pick_timed_out").exists())

    def test_locked_timeout_recheck_preserves_the_hold_and_budget(self) -> None:
        fx, skipped_at = self._held_skip("locked")
        rnd = fx.round(1)
        for offset in (
            HOLD - timedelta(milliseconds=1),
            HOLD + timedelta(milliseconds=1999),
        ):
            with self.subTest(offset=offset):
                with (
                    patch(
                        "draft.tasks.team_tick.timezone.now",
                        return_value=skipped_at + offset,
                    ),
                    patch(
                        "draft.tasks.team_tick.read_timeout_candidate",
                        return_value=(rnd.pk, rnd.started_at),
                    ),
                ):
                    self.assertIsNone(teamdraft_tick._check_timeout_sync(fx.draft.pk))
        rnd.refresh_from_db()
        self.assertEqual(rnd.skip_count, 1)
        self.assertIsNone(rnd.timed_out_at)
        self.assertEqual(fx.team_of(rnd.captain).draft_reserve_ms, 1000)
        self.assertFalse(fx.events("pick_timed_out").exists())

    def test_timeout_fires_once_grace_and_reserve_run_out_after_the_hold(self) -> None:
        fx, skipped_at = self._held_skip("fire")
        rnd = fx.round(1)
        captain = rnd.captain
        deadline = skipped_at + HOLD + timedelta(milliseconds=2000)
        self.assertIsNone(self._candidate_at(fx, deadline - timedelta(milliseconds=1)))
        self.assertEqual(
            self._candidate_at(fx, deadline),
            (rnd.pk, skipped_at + HOLD),
        )
        with patch("draft.tasks.team_tick.timezone.now", return_value=deadline):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertIsNotNone(teamdraft_tick._check_timeout_sync(fx.draft.pk))
        timed_out = fx.events("pick_timed_out").get()
        self.assertEqual(timed_out.payload["captain_id"], captain.pk)
        self.assertEqual(timed_out.payload["elapsed_ms"], 2000)
        self.assertEqual(timed_out.payload["reserve_used_ms"], 1000)
        self.assertEqual(fx.team_of(captain).draft_reserve_ms, 0)
        self.assertEqual(fx.round(1).skip_count, 2)


class TieRollHoldPauseTests(NoTickThreadTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.fx = TimedDraftFixture(
            style="shuffle", captain_mmrs=TIED_AFTER_PICK, prefix="pause"
        )
        self.picked_at = timezone.now()
        _started(self.fx, now=self.picked_at)
        _pick_at(self, self.fx, self.fx.round(1), self.picked_at)
        self.factory = APIRequestFactory()

    def _call(self, view, now: datetime) -> Response:
        request = self.factory.post(f"/api/draft/{self.fx.draft.pk}/x/")
        force_authenticate(request, user=self.fx.staff)
        with patch("draft.views.team.timezone.now", return_value=now):
            with self.captureOnCommitCallbacks(execute=True):
                return view(request, self.fx.draft.pk)

    def test_pause_and_resume_during_hold_keep_the_remaining_hold(self):
        held_start = self.fx.round(2).started_at
        t0 = self.picked_at + timedelta(seconds=1)
        self.assertEqual(self._call(teamdraft_pause, t0).status_code, 200)
        paused_for = timedelta(seconds=20)
        self.assertEqual(self._call(teamdraft_resume, t0 + paused_for).status_code, 200)
        resumed_start = self.fx.round(2).started_at
        shift = resumed_start - held_start
        # Shifted by the pause plus the resume countdown: the unspent hold is still ahead.
        self.assertGreaterEqual(shift, paused_for)
        self.assertGreater(resumed_start, t0 + paused_for)
        self.start_tick.assert_called()
