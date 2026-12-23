from datetime import datetime, timedelta
from typing import Any

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from seasons.log_actions import SeasonLogAction
from seasons.models import (
    RescheduleProposal,
    Season,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
)
from seasons.services.schedule import generate_next_swiss_round
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_org_league,
    make_org_member,
    start_season,
)
from seasons.tests.test_permissions_matrix import (
    match_url,
    proposal_respond_url,
    proposal_withdraw_url,
    propose_url,
    report_url,
    schedule_url,
)

FLAGS: tuple[str, ...] = (
    "can_propose_reschedule",
    "can_respond_reschedule",
    "can_withdraw_reschedule",
)


def iso(at: datetime) -> str:
    return at.isoformat()


class RescheduleBase(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.admin = make_org_member(self.org)
        self.league.admins.add(self.admin)
        self.staff = make_org_member(self.org)
        self.league.staff.add(self.staff)
        self.season, self.teams = make_closed_season(self.org, self.league, 4)
        start_season(self.season)
        self.season.refresh_from_db()
        self.slot = (timezone.now() + timedelta(days=3)).replace(microsecond=0)
        self.match = self.future_match()
        assert self.match.team_a is not None and self.match.team_b is not None
        self.a: SeasonTeam = self.match.team_a
        self.b: SeasonTeam = self.match.team_b

    def future_match(self, slot: datetime | None = None) -> SeasonMatch:
        match = SeasonMatch.objects.filter(
            season=self.season, round=1, status="scheduled", team_b__isnull=False
        ).first()
        assert match is not None
        slot = slot or self.slot
        SeasonMatch.objects.filter(pk=match.pk).update(
            default_slot_at=slot, scheduled_at=slot
        )
        match.refresh_from_db()
        return match

    def client_for(self, user: CustomUser | None) -> APIClient:
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        return client

    def assert_code(self, response: Any, status: int, code: str | None = None) -> None:
        self.assertEqual(response.status_code, status, response.content)
        if code is not None:
            self.assertEqual(response.json()["code"], code)

    def propose(
        self, team: SeasonTeam, at: datetime, match: SeasonMatch | None = None
    ) -> Any:
        return self.client_for(team.captain).post(
            propose_url(match or self.match), {"proposed_at": iso(at)}, format="json"
        )

    def proposed(self, at: datetime | None = None) -> RescheduleProposal:
        response = self.propose(self.a, at or self.slot + timedelta(days=1))
        self.assert_code(response, 201)
        return RescheduleProposal.objects.get(pk=response.json()["pk"])

    def respond(
        self, user: CustomUser | None, proposal: RescheduleProposal, accept: bool
    ) -> Any:
        return self.client_for(user).post(
            proposal_respond_url(proposal), {"accept": accept}, format="json"
        )

    def withdraw(self, user: CustomUser | None, proposal: RescheduleProposal) -> Any:
        return self.client_for(user).post(
            proposal_withdraw_url(proposal), {}, format="json"
        )

    def set_time(self, user: CustomUser | None, at: datetime) -> Any:
        return self.client_for(user).put(
            schedule_url(self.match), {"scheduled_at": iso(at)}, format="json"
        )


class ProposeTest(RescheduleBase):
    def test_propose_within_window_of_default_slot_at(self) -> None:
        target = self.slot + timedelta(days=3)
        response = self.propose(self.a, target)
        self.assert_code(response, 201)
        body = response.json()
        self.assertEqual(body["status"], "pending")
        self.assertEqual(body["proposed_by_team_id"], self.a.pk)
        self.assertEqual(body["match_id"], self.match.pk)
        proposal = RescheduleProposal.objects.get(pk=body["pk"])
        self.assertEqual(proposal.proposed_at, target)
        self.assertEqual(proposal.proposed_by_id, self.a.captain_id)
        self.assertTrue(
            SeasonLog.objects.filter(
                season=self.season, action=SeasonLogAction.RESCHEDULE_PROPOSED
            ).exists()
        )
        self.match.refresh_from_db()
        self.assertEqual(self.match.scheduled_at, self.slot)

    def test_propose_outside_window_refused(self) -> None:
        for target in (
            self.slot + timedelta(days=3, minutes=1),
            self.slot - timedelta(days=2, hours=23),
        ):
            with self.subTest(target=target):
                self.assert_code(self.propose(self.b, target), 400, "window_violation")
        self.assertFalse(RescheduleProposal.objects.exists())

    def test_window_anchored_on_default_slot_not_scheduled_at(self) -> None:
        SeasonMatch.objects.filter(pk=self.match.pk).update(
            scheduled_at=self.slot + timedelta(days=3)
        )
        self.assert_code(
            self.propose(self.a, self.slot + timedelta(days=5)), 400, "window_violation"
        )
        self.assert_code(self.propose(self.a, self.slot + timedelta(days=2)), 201)

    def test_propose_after_scheduled_at_refused(self) -> None:
        past = timezone.now() - timedelta(minutes=5)
        SeasonMatch.objects.filter(pk=self.match.pk).update(scheduled_at=past)
        self.assert_code(self.propose(self.a, self.slot), 400, "window_violation")
        self.assertFalse(RescheduleProposal.objects.exists())

    def test_proposed_at_at_least_one_hour_ahead_on_propose_and_accept(self) -> None:
        soon = self.future_match(timezone.now() + timedelta(hours=2))
        self.assert_code(
            self.propose(self.a, timezone.now() + timedelta(minutes=30), soon),
            400,
            "window_violation",
        )
        at = timezone.now() + timedelta(minutes=90)
        response = self.propose(self.a, at, soon)
        self.assert_code(response, 201)
        proposal = RescheduleProposal.objects.get(pk=response.json()["pk"])
        RescheduleProposal.objects.filter(pk=proposal.pk).update(
            proposed_at=timezone.now() + timedelta(minutes=30)
        )
        self.assert_code(
            self.respond(self.b.captain, proposal, True), 400, "window_violation"
        )
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "pending")
        soon.refresh_from_db()
        self.assertEqual(soon.scheduled_at, soon.default_slot_at)

    def test_one_pending_per_match(self) -> None:
        self.proposed()
        self.assert_code(
            self.propose(self.b, self.slot + timedelta(hours=5)),
            400,
            "proposal_pending",
        )
        self.assertEqual(RescheduleProposal.objects.count(), 1)

    def test_third_captain_and_staff_cannot_propose(self) -> None:
        third = next(t for t in self.teams if t.pk not in (self.a.pk, self.b.pk))
        response = self.client_for(third.captain).post(
            propose_url(self.match),
            {"proposed_at": iso(self.slot + timedelta(days=1))},
            format="json",
        )
        self.assert_code(response, 403, "not_captain")
        response = self.client_for(self.staff).post(
            propose_url(self.match),
            {"proposed_at": iso(self.slot + timedelta(days=1))},
            format="json",
        )
        self.assert_code(response, 403, "not_captain")
        self.assertFalse(RescheduleProposal.objects.exists())

    def test_null_slot_not_scheduled(self) -> None:
        for field in ("scheduled_at", "default_slot_at"):
            with self.subTest(field=field):
                SeasonMatch.objects.filter(pk=self.match.pk).update(
                    default_slot_at=self.slot, scheduled_at=self.slot
                )
                SeasonMatch.objects.filter(pk=self.match.pk).update(**{field: None})
                self.assert_code(
                    self.propose(self.a, self.slot + timedelta(days=1)),
                    400,
                    "not_scheduled",
                )
        self.assertFalse(RescheduleProposal.objects.exists())

    def test_half_filled_match_not_ready(self) -> None:
        SeasonMatch.objects.filter(pk=self.match.pk).update(team_b=None)
        self.assert_code(
            self.propose(self.a, self.slot + timedelta(days=1)), 400, "match_not_ready"
        )

    def test_naive_datetime_rejected(self) -> None:
        naive = (self.slot + timedelta(days=1)).replace(tzinfo=None).isoformat()
        response = self.client_for(self.a.captain).post(
            propose_url(self.match), {"proposed_at": naive}, format="json"
        )
        self.assert_code(response, 400)
        self.assertEqual(set(response.json()), {"detail", "code"})
        response = self.client_for(self.staff).put(
            schedule_url(self.match), {"scheduled_at": naive}, format="json"
        )
        self.assert_code(response, 400)
        self.assertFalse(RescheduleProposal.objects.exists())
        self.match.refresh_from_db()
        self.assertEqual(self.match.scheduled_at, self.slot)

    def test_late_swiss_round_window(self) -> None:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=3
        )
        start_season(season)
        complete_round(season, 1)
        now = timezone.now()
        created = generate_next_swiss_round(season, self.admin, now=now)
        match = next(m for m in created if m.team_b_id is not None)
        assert match.default_slot_at is not None and match.team_a is not None
        self.assertGreater(match.default_slot_at, now)
        self.assertEqual(match.scheduled_at, match.default_slot_at)
        response = self.propose(
            match.team_a, match.default_slot_at + timedelta(days=2), match
        )
        self.assert_code(response, 201)
        RescheduleProposal.objects.filter(match=match).update(status="withdrawn")
        self.assert_code(
            self.propose(
                match.team_a, match.default_slot_at + timedelta(days=4), match
            ),
            400,
            "window_violation",
        )


class RespondTest(RescheduleBase):
    def test_only_opponent_captain_responds(self) -> None:
        proposal = self.proposed()
        third = next(t for t in self.teams if t.pk not in (self.a.pk, self.b.pk))
        for user in (self.a.captain, third.captain, self.staff, self.admin):
            with self.subTest(user=user):
                self.assert_code(self.respond(user, proposal, True), 403, "not_captain")
        self.assertIn(self.respond(None, proposal, True).status_code, (401, 403))
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "pending")

    def test_accept_sets_scheduled_at_not_default_slot_at(self) -> None:
        target = self.slot + timedelta(days=1, hours=2)
        proposal = self.proposed(target)
        response = self.respond(self.b.captain, proposal, True)
        self.assert_code(response, 200)
        self.assertEqual(response.json()["status"], "accepted")
        self.assertIsNotNone(response.json()["responded_at"])
        self.match.refresh_from_db()
        self.assertEqual(self.match.scheduled_at, target)
        self.assertEqual(self.match.default_slot_at, self.slot)
        proposal.refresh_from_db()
        self.assertEqual(proposal.responded_by_id, self.b.captain_id)
        self.assertTrue(
            SeasonLog.objects.filter(
                season=self.season, action=SeasonLogAction.RESCHEDULE_RESPONDED
            ).exists()
        )
        self.assert_code(
            self.respond(self.b.captain, proposal, True), 400, "proposal_closed"
        )

    def test_decline_keeps_schedule(self) -> None:
        proposal = self.proposed()
        response = self.respond(self.b.captain, proposal, False)
        self.assert_code(response, 200)
        self.assertEqual(response.json()["status"], "declined")
        self.match.refresh_from_db()
        self.assertEqual(self.match.scheduled_at, self.slot)
        self.assert_code(self.propose(self.b, self.slot + timedelta(hours=3)), 201)

    def test_respond_on_forfeit_refused_match_closed(self) -> None:
        proposal = self.proposed()
        SeasonMatch.objects.filter(pk=self.match.pk).update(
            status="forfeit", forfeit_by=self.a, winner=self.b
        )
        self.assert_code(
            self.respond(self.b.captain, proposal, True), 400, "match_closed"
        )
        self.assert_code(self.withdraw(self.a.captain, proposal), 400, "match_closed")

    def test_proposal_id_with_foreign_match_404(self) -> None:
        proposal = self.proposed()
        other = (
            SeasonMatch.objects.exclude(pk=self.match.pk)
            .filter(season=self.season, team_b__isnull=False)
            .first()
        )
        assert other is not None
        base = f"/api/seasons/{self.season.pk}/matches/{other.pk}/reschedule/{proposal.pk}/"
        for suffix, body in (("respond/", {"accept": True}), ("withdraw/", {})):
            with self.subTest(suffix=suffix):
                user = self.b.captain if suffix == "respond/" else self.a.captain
                response = self.client_for(user).post(
                    base + suffix, body, format="json"
                )
                self.assert_code(response, 404)
        foreign_season, _ = make_closed_season(self.org, self.league, 2)
        start_season(foreign_season)
        url = (
            f"/api/seasons/{foreign_season.pk}/matches/{self.match.pk}"
            f"/reschedule/{proposal.pk}/respond/"
        )
        response = self.client_for(self.b.captain).post(
            url, {"accept": True}, format="json"
        )
        self.assert_code(response, 404)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "pending")


class WithdrawTest(RescheduleBase):
    def test_proposer_withdraws(self) -> None:
        proposal = self.proposed()
        self.assert_code(self.withdraw(self.b.captain, proposal), 403, "not_captain")
        self.assert_code(self.withdraw(self.staff, proposal), 403, "not_captain")
        response = self.withdraw(self.a.captain, proposal)
        self.assert_code(response, 200)
        self.assertEqual(response.json()["status"], "withdrawn")
        self.assert_code(
            self.withdraw(self.a.captain, proposal), 400, "proposal_closed"
        )
        self.assertTrue(
            SeasonLog.objects.filter(
                season=self.season, action=SeasonLogAction.RESCHEDULE_WITHDRAWN
            ).exists()
        )


class StaffSetTimeTest(RescheduleBase):
    def test_staff_set_time_supersedes_pending(self) -> None:
        proposal = self.proposed()
        far = self.slot + timedelta(days=400)
        response = self.set_time(self.staff, far)
        self.assert_code(response, 200)
        self.assertEqual(datetime.fromisoformat(response.json()["scheduled_at"]), far)
        self.assertIsNone(response.json()["pending_reschedule"])
        self.match.refresh_from_db()
        self.assertEqual(self.match.scheduled_at, far)
        self.assertEqual(self.match.default_slot_at, self.slot)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "superseded")
        self.assertTrue(
            SeasonLog.objects.filter(
                season=self.season, action=SeasonLogAction.MATCH_SCHEDULED
            ).exists()
        )

    def test_staff_may_set_past_time(self) -> None:
        past = timezone.now() - timedelta(days=1)
        self.assert_code(self.set_time(self.admin, past), 200)

    def test_staff_set_time_refused_on_closed_match(self) -> None:
        SeasonMatch.objects.filter(pk=self.match.pk).update(status="cancelled")
        self.assert_code(self.set_time(self.staff, self.slot), 400, "match_closed")

    def test_captain_cannot_set_time(self) -> None:
        self.assert_code(self.set_time(self.a.captain, self.slot), 403)

    def test_report_supersedes_pending(self) -> None:
        proposal = self.proposed()
        SeasonMatch.objects.filter(pk=self.match.pk).update(
            scheduled_at=timezone.now() - timedelta(minutes=1)
        )
        response = self.client_for(self.b.captain).post(
            report_url(self.match),
            {"games": [{"winner_team_id": self.b.pk}] * 2},
            format="json",
        )
        self.assert_code(response, 200)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "superseded")


class ViewerFlagsTest(RescheduleBase):
    def flags(
        self, user: CustomUser | None, match: SeasonMatch | None = None
    ) -> dict[str, bool]:
        data = self.client_for(user).get(match_url(match or self.match)).json()
        return {flag: data["viewer"][flag] for flag in FLAGS}

    def users(self) -> dict[str, CustomUser | None]:
        third = next(t for t in self.teams if t.pk not in (self.a.pk, self.b.pk))
        return {
            "proposer": self.a.captain,
            "opponent": self.b.captain,
            "third": third.captain,
            "staff": self.staff,
            "admin": self.admin,
            "anon": None,
        }

    def check_against_posts(self, expected: dict[str, tuple[bool, bool, bool]]) -> None:
        users = self.users()
        for role, flags in expected.items():
            with self.subTest(role=role):
                self.assertEqual(tuple(self.flags(users[role]).values()), flags, role)

    def test_match_viewer_reschedule_flags(self) -> None:
        self.check_against_posts(
            {
                "proposer": (True, False, False),
                "opponent": (True, False, False),
                "third": (False, False, False),
                "staff": (False, False, False),
                "admin": (False, False, False),
                "anon": (False, False, False),
            }
        )
        for role in ("third", "staff", "admin"):
            with self.subTest(post=role):
                self.assert_code(
                    self.client_for(self.users()[role]).post(
                        propose_url(self.match),
                        {"proposed_at": iso(self.slot + timedelta(days=1))},
                        format="json",
                    ),
                    403,
                )
        proposal = self.proposed()
        self.check_against_posts(
            {
                "proposer": (False, False, True),
                "opponent": (False, True, False),
                "third": (False, False, False),
                "staff": (False, False, False),
                "admin": (False, False, False),
                "anon": (False, False, False),
            }
        )
        self.assert_code(
            self.propose(self.b, self.slot + timedelta(hours=2)),
            400,
            "proposal_pending",
        )
        self.assert_code(self.respond(self.a.captain, proposal, True), 403)
        self.assert_code(self.withdraw(self.b.captain, proposal), 403)
        self.assert_code(self.withdraw(self.a.captain, proposal), 200)
        self.check_against_posts({"proposer": (True, False, False)})

    def test_flags_false_on_closed_late_null_and_half_filled(self) -> None:
        proposal = self.proposed()
        cases: list[tuple[str, dict[str, Any], bool]] = [
            ("late", {"scheduled_at": timezone.now() - timedelta(minutes=1)}, True),
            ("null", {"scheduled_at": None}, True),
            ("closed", {"status": "cancelled"}, False),
            ("half", {"team_b": None}, False),
        ]
        for name, update, can_withdraw in cases:
            with self.subTest(case=name):
                SeasonMatch.objects.filter(pk=self.match.pk).update(
                    default_slot_at=self.slot,
                    scheduled_at=self.slot,
                    status="scheduled",
                    team_b=self.b,
                )
                SeasonMatch.objects.filter(pk=self.match.pk).update(**update)
                self.assertEqual(
                    tuple(self.flags(self.a.captain).values()),
                    (False, False, can_withdraw),
                )
                self.assertEqual(
                    tuple(self.flags(self.b.captain).values()), (False, False, False)
                )
                respond = self.respond(self.b.captain, proposal, True)
                self.assertGreaterEqual(respond.status_code, 400)
                proposal.refresh_from_db()
                self.assertEqual(proposal.status, "pending")
                propose = self.propose(self.a, self.slot + timedelta(days=1))
                self.assertGreaterEqual(propose.status_code, 400)

    def test_withdraw_flag_matches_post_after_scheduled_at(self) -> None:
        proposal = self.proposed()
        SeasonMatch.objects.filter(pk=self.match.pk).update(
            scheduled_at=timezone.now() - timedelta(minutes=1)
        )
        flags = self.flags(self.a.captain)
        self.assertTrue(flags["can_withdraw_reschedule"])
        self.assert_code(self.withdraw(self.a.captain, proposal), 200)


class SeasonFrozenTest(RescheduleBase):
    def test_reschedule_refused_outside_live_season(self) -> None:
        proposal = self.proposed()
        Season.objects.filter(pk=self.season.pk).update(status="completed")
        self.assert_code(
            self.propose(self.b, self.slot + timedelta(hours=3)), 400, "season_frozen"
        )
        self.assert_code(
            self.respond(self.b.captain, proposal, True), 400, "season_frozen"
        )
        self.assert_code(self.withdraw(self.a.captain, proposal), 400, "season_frozen")
        self.assert_code(self.set_time(self.staff, self.slot), 400, "season_frozen")
