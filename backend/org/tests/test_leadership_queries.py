from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone as tz

from app.models import CustomUser
from events.models import Event
from org.leadership.kinds import LeadershipKind
from org.leadership.queries import (
    CaptainRating,
    EventAggregate,
    captain_events,
    member_points,
    points_board,
    rating_board,
)
from org.leadership.rating import rate_params
from org.leadership.settings import get_leadership_settings, update_leadership_settings
from org.leadership.summary import member_payload
from org.leadership.traits import effective_traits
from org.models import ContributionEntry
from org.models_leadership import CaptainTrait, EventCaptain, OrgLeadershipSettings
from org.standing.periods import parse_period
from org.standing.scoring import Observation, weighted_rate
from org.tests.leadership_base import LeadershipTestCase, scores

AFTER_WINDOW = timedelta(hours=73)


class LeadershipQueriesTest(LeadershipTestCase):
    def setUp(self) -> None:
        self.enterContext(
            patch(
                "django.utils.timezone.now",
                return_value=datetime(2026, 12, 1, 6, 30, tzinfo=UTC),
            )
        )
        super().setUp()

    def board(
        self, now: datetime, *, include_unreleased: bool = False
    ) -> dict[int, CaptainRating]:
        return rating_board(
            self.org.pk,
            now=now,
            settings=get_leadership_settings(self.org),
            traits=effective_traits(self.org),
            include_unreleased=include_unreleased,
        )

    def points(
        self, now: datetime, *, include_unreleased: bool = False
    ) -> dict[int, int]:
        period = parse_period(self.org, None)
        return {
            row["org_user"]: row["total"]
            for row in points_board(
                self.org.pk,
                period,
                now=now,
                settings=get_leadership_settings(self.org),
                include_unreleased=include_unreleased,
            )
        }

    def events_for(
        self, captain: CustomUser, now: datetime, *, staff: bool
    ) -> list[EventAggregate]:
        return captain_events(
            self.ou(captain),
            now=now,
            settings=get_leadership_settings(self.org),
            traits=effective_traits(self.org),
            staff=staff,
        )

    def review_all(self, captain: CustomUser, mates: list[CustomUser]) -> None:
        for mate in mates:
            self.review(mate, captain)

    def test_unreleased_event_invisible_to_captain(self) -> None:
        self.run_snapshot()
        self.review_all(self.cap_a, self.mates_a)
        cap = self.ou(self.cap_a).pk
        now = tz.now()

        self.assertNotIn(cap, self.board(now))
        self.assertEqual(self.points(now)[cap], 15)
        self.assertEqual(self.events_for(self.cap_a, now, staff=False), [])
        self.assertEqual(
            member_points(
                self.ou(self.cap_a),
                now=now,
                settings=get_leadership_settings(self.org),
                include_unreleased=False,
            ),
            {"all_time": 15, "this_month": 15},
        )

        self.assertIn(cap, self.board(now, include_unreleased=True))
        self.assertEqual(self.points(now, include_unreleased=True)[cap], 25)
        staff_view = self.events_for(self.cap_a, now, staff=True)
        self.assertEqual(len(staff_view), 1)
        self.assertFalse(staff_view[0]["released"])
        self.assertEqual(staff_view[0]["reviews"], 3)

        later = now + AFTER_WINDOW
        rating = self.board(later)[cap]
        self.assertEqual(rating.reviews, 3)
        self.assertEqual(self.points(later)[cap], 25)
        released = self.events_for(self.cap_a, later, staff=False)
        self.assertEqual(len(released), 1)
        self.assertTrue(released[0]["released"])
        self.assertEqual(released[0]["reviews"], 3)
        self.assertEqual(released[0]["rating"], 5.0)
        self.assertEqual(released[0]["captain_rating_points"], 10)
        self.assertNotIn("pool_size", released[0])

    def test_member_points_use_event_end_month_in_org_timezone(self) -> None:
        now = datetime(2026, 12, 1, 5, 30, tzinfo=UTC)
        Event.objects.filter(pk=self.event.pk).update(
            scheduled_at=now - timedelta(hours=4),
            ends_at=now - timedelta(hours=1),
        )
        self.run_snapshot(now=now)
        for mate in self.mates_a:
            self.review(mate, self.cap_a, now=now)
        captain = self.ou(self.cap_a)
        settings = get_leadership_settings(self.org)

        for at, expected in ((now - timedelta(hours=1), 15), (now, 0)):
            with self.subTest(now=at):
                self.assertEqual(
                    member_points(
                        captain,
                        now=at,
                        settings=settings,
                        include_unreleased=False,
                    ),
                    {"all_time": 15, "this_month": expected},
                )

    def test_below_minimum_never_releases(self) -> None:
        self.run_snapshot()
        self.review(self.mates_a[0], self.cap_a)
        later = tz.now() + AFTER_WINDOW
        self.assertNotIn(self.ou(self.cap_a).pk, self.board(later))
        self.assertEqual(self.events_for(self.cap_a, later, staff=False), [])

    def test_event_aggregate_needs_three(self) -> None:
        self.run_snapshot()
        self.review_all(self.cap_a, self.mates_a)
        self.review_all(self.cap_b, self.mates_b)
        later = tz.now() + AFTER_WINDOW

        (two,) = self.events_for(self.cap_b, later, staff=False)
        self.assertTrue(two["released"])
        self.assertIsNone(two["reviews"])
        self.assertIsNone(two["rating"])
        self.assertIsNone(two["traits"])
        self.assertEqual(two["captain_rating_points"], 10)

        (three,) = self.events_for(self.cap_a, later, staff=False)
        self.assertEqual(three["reviews"], 3)
        self.assertEqual(three["rating"], 5.0)
        self.assertEqual(
            [t["key"] for t in three["traits"]],
            ["communication", "drafting", "composure", "sportsmanship"],
        )

        (staff,) = self.events_for(self.cap_b, later, staff=True)
        self.assertEqual(staff["reviews"], 2)

    def _older_event(self, days_ago: int) -> Event:
        event, tournament = self.make_event("Older")
        self.make_team("Alpha old", self.cap_a, self.mates_a, tournament=tournament)
        for user in [self.cap_a, *self.mates_a]:
            self.admit(user, event)
        self.run_snapshot(event)
        for mate in self.mates_a:
            self.review(mate, self.cap_a, 1, event=event)
        Event.objects.filter(pk=event.pk).update(
            scheduled_at=tz.now() - timedelta(days=days_ago)
        )
        event.refresh_from_db()
        return event

    def test_rating_decay_and_ranked_threshold(self) -> None:
        self.run_snapshot()
        self.review_all(self.cap_a, self.mates_a)
        self.review_all(self.cap_b, self.mates_b)
        later = tz.now() + AFTER_WINDOW
        board = self.board(later)
        self.assertEqual(board[self.ou(self.cap_b).pk].status, "new")
        self.assertEqual(board[self.ou(self.cap_a).pk].status, "ranked")

        older = self._older_event(100)
        self.event.refresh_from_db()
        params = rate_params(get_leadership_settings(self.org))
        expected = weighted_rate(
            [Observation(1.0, self.event.scheduled_at)] * 3
            + [Observation(0.0, older.scheduled_at)] * 3,
            now=later,
            params=params,
        )
        rating = self.board(later)[self.ou(self.cap_a).pk]
        self.assertEqual(rating.reviews, 6)
        communication = CaptainTrait.objects.get(
            organization=self.org, key="communication"
        )
        self.assertAlmostEqual(rating.traits[communication.pk], expected.rate)
        self.assertGreater(expected.rate, 0.5)

        Event.objects.filter(pk=older.pk).update(
            scheduled_at=tz.now() - timedelta(days=800)
        )
        rating = self.board(later)[self.ou(self.cap_a).pk]
        self.assertEqual(rating.reviews, 3)
        recent_only = weighted_rate(
            [Observation(1.0, self.event.scheduled_at)] * 3, now=later, params=params
        )
        self.assertAlmostEqual(rating.traits[communication.pk], recent_only.rate)

    def test_inactive_trait_excluded_from_overall(self) -> None:
        self.run_snapshot()
        for mate in self.mates_a:
            self.review(mate, self.cap_a, {**scores(5), "communication": 1})
        later = tz.now() + AFTER_WINDOW
        before = self.board(later)[self.ou(self.cap_a).pk]
        CaptainTrait.objects.filter(organization=self.org, key="communication").update(
            active=False
        )
        after = self.board(later)[self.ou(self.cap_a).pk]
        communication = CaptainTrait.objects.get(
            organization=self.org, key="communication"
        )
        self.assertNotIn(communication.pk, after.traits)
        self.assertEqual(len(after.traits), 3)
        self.assertAlmostEqual(
            after.overall, sum(after.traits.values()) / len(after.traits)
        )
        self.assertGreater(after.overall, before.overall)


class ReleaseGateQueriesTest(LeadershipTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_snapshot()
        for mate in self.mates_a:
            self.review(mate, self.cap_a)
        for mate in self.mates_b:
            self.review(mate, self.cap_b)
        self.later = tz.now() + AFTER_WINDOW

    def gate(self, hours: int | None = None) -> None:
        OrgLeadershipSettings.objects.update_or_create(
            organization=self.org,
            defaults={
                "require_staff_release": True,
                "auto_release_after_hours": hours,
            },
        )

    def release(self, captain: CustomUser) -> None:
        EventCaptain.objects.filter(pk=self.snapshot(captain).pk).update(
            released_at=tz.now()
        )

    def rated(self, now: datetime) -> set[int]:
        return set(
            rating_board(
                self.org.pk,
                now=now,
                settings=get_leadership_settings(self.org),
                traits=effective_traits(self.org),
            )
        )

    def board_points(self, now: datetime) -> dict[int, int]:
        return {
            row["org_user"]: row["total"]
            for row in points_board(
                self.org.pk,
                parse_period(self.org, None),
                now=now,
                settings=get_leadership_settings(self.org),
            )
        }

    def own_points(self, captain: CustomUser, now: datetime) -> int:
        return member_points(
            self.ou(captain),
            now=now,
            settings=get_leadership_settings(self.org),
            include_unreleased=False,
        )["all_time"]

    def rating_points(self, captain: CustomUser) -> int:
        return (
            ContributionEntry.objects.nocache()
            .get(
                org_user__user=captain,
                kind=LeadershipKind.CAPTAIN_RATING.value,
                event=self.event,
                track="leadership",
            )
            .points
        )

    def test_gate_hides_rating_until_release(self) -> None:
        self.gate()
        cap = self.ou(self.cap_a).pk
        self.assertNotIn(cap, self.rated(self.later))
        self.release(self.cap_a)
        self.assertIn(cap, self.rated(self.later))

    def test_gate_hides_captain_rating_points_but_keeps_other_kinds(self) -> None:
        self.gate()
        a, b = self.ou(self.cap_a).pk, self.ou(self.cap_b).pk
        a_rating, b_rating = (
            self.rating_points(self.cap_a),
            self.rating_points(self.cap_b),
        )
        self.assertGreater(a_rating, 0)
        self.assertGreater(b_rating, 0)
        self.assertEqual(self.own_points(self.cap_a, self.later), 5 + 10)
        self.assertEqual(self.own_points(self.cap_b, self.later), 5 + 6)
        self.assertEqual(self.board_points(self.later), {a: 5 + 10, b: 5 + 6})

        self.release(self.cap_a)
        self.assertEqual(self.own_points(self.cap_a, self.later), 5 + 10 + a_rating)
        self.assertEqual(self.own_points(self.cap_b, self.later), 5 + 6)
        self.assertEqual(
            self.board_points(self.later), {a: 5 + 10 + a_rating, b: 5 + 6}
        )

    def test_captain_events_gate(self) -> None:
        self.gate()
        captain = self.ou(self.cap_a)
        settings = get_leadership_settings(self.org)
        traits = effective_traits(self.org)
        hidden = captain_events(
            captain, now=self.later, settings=settings, traits=traits, staff=False
        )
        self.assertEqual(hidden, [])
        (row,) = captain_events(
            captain, now=self.later, settings=settings, traits=traits, staff=True
        )
        self.assertFalse(row["released"])
        self.release(self.cap_a)
        (row,) = captain_events(
            captain, now=self.later, settings=settings, traits=traits, staff=False
        )
        self.assertTrue(row["released"])
        self.assertEqual(row["captain_rating_points"], self.rating_points(self.cap_a))

    def test_floor_raise_hides_rating_and_points_together(self) -> None:
        b = self.ou(self.cap_b).pk
        b_rating = self.rating_points(self.cap_b)
        self.assertIn(b, self.rated(self.later))
        self.assertEqual(self.board_points(self.later)[b], 5 + 6 + b_rating)
        update_leadership_settings(
            self.org, actor=self.admin, changes={"rating_min_reviewers": 3}
        )
        self.assertNotIn(b, self.rated(self.later))
        self.assertEqual(self.board_points(self.later)[b], 5 + 6)
        self.assertEqual(self.own_points(self.cap_b, self.later), 5 + 6)
        self.assertIn(self.ou(self.cap_a).pk, self.rated(self.later))

    def test_auto_release_shows_points_and_rating_together(self) -> None:
        self.gate(hours=24)
        closes = self.snapshot(self.cap_a).window_closes_at
        a = self.ou(self.cap_a).pk
        a_rating = self.rating_points(self.cap_a)
        before = closes + timedelta(hours=24) - timedelta(seconds=1)
        self.assertNotIn(a, self.rated(before))
        self.assertEqual(self.own_points(self.cap_a, before), 5 + 10)
        at = closes + timedelta(hours=24)
        self.assertIn(a, self.rated(at))
        self.assertEqual(self.own_points(self.cap_a, at), 5 + 10 + a_rating)
        self.assertEqual(self.board_points(at)[a], 5 + 10 + a_rating)

    def test_member_payload_self_ignores_staff_flag(self) -> None:
        self.gate()
        captain = self.ou(self.cap_a)

        def payload(viewer_user_id: int) -> dict:
            return member_payload(
                captain,
                now=self.later,
                detail=True,
                staff=True,
                viewer_user_id=viewer_user_id,
            )

        own = payload(self.cap_a.pk)
        self.assertIsNone(own["rating"])
        self.assertEqual(own["reviews"], 0)
        self.assertEqual(own["events"], [])
        self.assertEqual(own["points"], 5 + 10)

        other = payload(self.admin.pk)
        self.assertIsNotNone(other["rating"])
        self.assertEqual(len(other["events"]), 1)
        self.assertFalse(other["events"][0]["released"])
        self.assertEqual(other["points"], 5 + 10 + self.rating_points(self.cap_a))


@override_settings(CACHEOPS_ENABLED=False)
class LeadershipQueryBudgetTest(LeadershipTestCase):
    def seed(self, captains: int) -> None:
        event, tournament = self.make_event(f"Budget {captains}")
        pairs: list[tuple[CustomUser, list[CustomUser]]] = []
        for i in range(captains):
            cap = self.make_user(f"bq{captains}_c{i}")
            mates = [self.make_user(f"bq{captains}_c{i}_m{j}") for j in range(2)]
            self.make_team(f"T{captains}-{i}", cap, mates, tournament=tournament)
            for user in [cap, *mates]:
                self.admit(user, event)
            pairs.append((cap, mates))
        self.run_snapshot(event)
        for cap, mates in pairs:
            for mate in mates:
                self.review(mate, cap, event=event)

    def board_queries(self, expected_captains: int) -> int:
        settings = get_leadership_settings(self.org)
        traits = effective_traits(self.org)
        later = tz.now() + AFTER_WINDOW
        with CaptureQueriesContext(connection) as ctx:
            result = rating_board(
                self.org.pk, now=later, settings=settings, traits=traits
            )
        self.assertEqual(len(result), expected_captains)
        return len(ctx.captured_queries)

    def test_rating_board_one_query(self) -> None:
        self.seed(3)
        self.assertEqual(self.board_queries(3), 1)
        self.seed(10)
        self.assertEqual(self.board_queries(13), 1)

    def test_captain_events_at_most_three_queries(self) -> None:
        self.run_snapshot()
        for mate in self.mates_a:
            self.review(mate, self.cap_a)
        captain = self.ou(self.cap_a)
        settings = get_leadership_settings(self.org)
        traits = effective_traits(self.org)
        later = tz.now() + AFTER_WINDOW
        with CaptureQueriesContext(connection) as ctx:
            rows = captain_events(
                captain, now=later, settings=settings, traits=traits, staff=True
            )
        self.assertEqual(len(rows), 1)
        self.assertLessEqual(len(ctx.captured_queries), 3)
