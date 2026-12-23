from collections.abc import Callable
from datetime import timedelta
from typing import Any

from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from app.models import CustomUser
from seasons.log_actions import SeasonLogAction
from seasons.models import (
    Division,
    RescheduleProposal,
    Season,
    SeasonGame,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.permissions import has_conflict
from seasons.services.lifecycle import transition
from seasons.services.schedule import generate_next_swiss_round
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_match,
    make_org_league,
    make_org_member,
    make_team,
    start_season,
)
from seasons.tests.test_permissions_matrix import (
    cancel_url,
    confirm_url,
    match_url,
    reject_url,
    report_url,
    respond_url,
    result_url,
)

REDACTED_FIELDS: tuple[str, ...] = (
    "reported_by_team_id",
    "report_response",
    "report_dispute_reason",
)


def games(*winners: SeasonTeam | int, steam: int | None = None) -> dict[str, Any]:
    out = []
    for w in winners:
        game: dict[str, Any] = {"winner_team_id": w if isinstance(w, int) else w.pk}
        if steam is not None:
            game["steam_match_id"] = steam
        out.append(game)
    return {"games": out}


class ResultsBase(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.admin = make_org_member(self.org)
        self.league.admins.add(self.admin)
        self.staff = make_org_member(self.org)
        self.league.staff.add(self.staff)

    def client_for(self, user: CustomUser | None) -> APIClient:
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        return client

    def assert_code(self, response: Any, status: int, code: str | None = None) -> None:
        self.assertEqual(response.status_code, status, response.content)
        if code is not None:
            self.assertEqual(response.json()["code"], code)

    def started(
        self, teams: int = 4, **overrides: Any
    ) -> tuple[Season, list[SeasonTeam]]:
        season, built = make_closed_season(self.org, self.league, teams, **overrides)
        start_season(season)
        season.refresh_from_db()
        return season, built

    def first_match(self, season: Season) -> SeasonMatch:
        match = SeasonMatch.objects.filter(
            season=season, round=1, status="scheduled", team_b__isnull=False
        ).first()
        assert match is not None
        return match

    def teams_of(self, match: SeasonMatch) -> tuple[SeasonTeam, SeasonTeam]:
        assert match.team_a is not None and match.team_b is not None
        return match.team_a, match.team_b

    def captain(self, team: SeasonTeam) -> APIClient:
        return self.client_for(team.captain)

    def report(self, match: SeasonMatch, team: SeasonTeam, *winners: SeasonTeam) -> Any:
        return self.captain(team).post(
            report_url(match), games(*winners), format="json"
        )

    def reported(
        self, best_of: int | None = None, **overrides: Any
    ) -> tuple[Season, SeasonMatch, SeasonTeam, SeasonTeam]:
        if best_of is not None:
            overrides["match_best_of"] = best_of
        season, _ = self.started(**overrides)
        match = self.first_match(season)
        a, b = self.teams_of(match)
        winners = [a] * ((match.best_of + 2) // 2)
        self.assert_code(self.report(match, a, *winners), 200)
        match.refresh_from_db()
        return season, match, a, b

    def assert_invariant(self, season: Season) -> None:
        for match in SeasonMatch.objects.filter(season=season):
            rows = list(SeasonGame.objects.filter(match=match))
            if match.status == "completed" and match.team_b_id is not None:
                self.assertEqual(
                    match.team_a_wins, sum(g.winner_id == match.team_a_id for g in rows)
                )
                self.assertEqual(
                    match.team_b_wins, sum(g.winner_id == match.team_b_id for g in rows)
                )
            else:
                self.assertEqual(rows, [], match.status)
            if match.status != "reported":
                self.assertIsNone(match.reported_games)
                self.assertIsNone(match.reported_by_team_id)
                self.assertEqual(match.report_response, "")
                self.assertEqual(match.report_dispute_reason, "")


class ReportTest(ResultsBase):
    def test_captain_report_stores_reported_games_only(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        a, b = self.teams_of(match)
        response = self.report(match, b, a, b)
        self.assert_code(response, 200)
        match.refresh_from_db()
        self.assertEqual(match.status, "reported")
        self.assertEqual(
            match.reported_games,
            [
                {"winner_team_id": a.pk, "steam_match_id": None},
                {"winner_team_id": b.pk, "steam_match_id": None},
            ],
        )
        self.assertEqual(match.reported_by_team_id, b.pk)
        self.assertEqual(match.reported_by_id, b.captain_id)
        self.assertIsNotNone(match.reported_at)
        self.assertEqual((match.team_a_wins, match.team_b_wins), (0, 0))
        self.assertIsNone(match.winner_id)
        self.assertFalse(SeasonGame.objects.filter(match=match).exists())
        self.assertTrue(
            SeasonLog.objects.filter(
                season=season, action=SeasonLogAction.MATCH_REPORTED
            ).exists()
        )

    def test_report_before_scheduled_at_refused(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        SeasonMatch.objects.filter(pk=match.pk).update(
            scheduled_at=timezone.now() + timedelta(hours=2)
        )
        a, _ = self.teams_of(match)
        self.assert_code(self.report(match, a, a, a), 400, "too_early")
        match.refresh_from_db()
        self.assertEqual(match.status, "scheduled")

    def test_report_null_scheduled_at_refused(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        SeasonMatch.objects.filter(pk=match.pk).update(scheduled_at=None)
        a, _ = self.teams_of(match)
        self.assert_code(self.report(match, a, a, a), 400, "not_scheduled")

    def test_report_half_filled_match_not_ready(self) -> None:
        season, teams = self.started()
        half = make_match(
            season,
            teams[0],
            None,
            stage="playoff",
            round=1,
            position=1,
            scheduled_at=timezone.now() - timedelta(hours=1),
        )
        self.assert_code(
            self.report(half, teams[0], teams[0], teams[0]), 400, "match_not_ready"
        )

    def test_third_captain_cannot_report(self) -> None:
        season, teams = self.started()
        match = self.first_match(season)
        third = next(t for t in teams if t.pk not in {match.team_a_id, match.team_b_id})
        a, _ = self.teams_of(match)
        self.assert_code(self.report(match, third, a, a), 403, "not_captain")
        match.refresh_from_db()
        self.assertEqual(match.status, "scheduled")
        self.assertIsNone(match.reported_games)

    def test_report_refused_unless_scheduled(self) -> None:
        _, match, a, b = self.reported()
        first = match.reported_games
        self.assert_code(self.report(match, b, b, b), 400, "match_closed")
        match.refresh_from_db()
        self.assertEqual(match.reported_games, first)
        self.assertEqual(match.reported_by_team_id, a.pk)
        for status in ("completed", "forfeit"):
            with self.subTest(status=status):
                SeasonMatch.objects.filter(pk=match.pk).update(
                    status=status,
                    reported_games=None,
                    reported_by_team=None,
                    winner=a,
                )
                self.assert_code(self.report(match, a, a, a), 400, "match_closed")
                match.refresh_from_db()
                self.assertEqual(match.status, status)
                self.assertIsNone(match.reported_games)

    def test_report_supersedes_pending_proposal(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        a, b = self.teams_of(match)
        proposal = RescheduleProposal.objects.create(
            match=match,
            proposed_by_team=b,
            proposed_at=timezone.now() + timedelta(days=1),
        )
        self.assert_code(self.report(match, a, a, a), 200)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "superseded")


class RespondTest(ResultsBase):
    def respond(self, match: SeasonMatch, team: SeasonTeam, body: dict) -> Any:
        return self.captain(team).post(respond_url(match), body, format="json")

    def test_opponent_acknowledges(self) -> None:
        _, match, _, b = self.reported()
        response = self.respond(match, b, {"agree": True})
        self.assert_code(response, 200)
        self.assertEqual(response.json()["report_response"], "acknowledged")
        match.refresh_from_db()
        self.assertEqual(
            (match.status, match.report_response), ("reported", "acknowledged")
        )
        self.assertEqual((match.team_a_wins, match.team_b_wins), (0, 0))

    def test_opponent_disputes_requires_reason(self) -> None:
        _, match, _, b = self.reported()
        for body in ({"agree": False}, {"agree": False, "reason": "   "}):
            with self.subTest(body=body):
                self.assert_code(self.respond(match, b, body), 400, "reason_required")
        match.refresh_from_db()
        self.assertEqual(match.report_response, "")
        response = self.respond(match, b, {"agree": False, "reason": "We won game 2"})
        self.assert_code(response, 200)
        match.refresh_from_db()
        self.assertEqual(match.report_response, "disputed")
        self.assertEqual(match.report_dispute_reason, "We won game 2")
        self.assertEqual(match.status, "reported")

    def test_reporter_cannot_respond(self) -> None:
        _, match, a, _ = self.reported()
        self.assert_code(self.respond(match, a, {"agree": True}), 403, "not_captain")
        match.refresh_from_db()
        self.assertEqual(match.report_response, "")

    def test_second_response_refused(self) -> None:
        _, match, _, b = self.reported()
        self.assert_code(self.respond(match, b, {"agree": True}), 200)
        self.assert_code(
            self.respond(match, b, {"agree": False, "reason": "changed my mind"}),
            400,
            "already_responded",
        )
        match.refresh_from_db()
        self.assertEqual(match.report_response, "acknowledged")


class StaffResultTest(ResultsBase):
    def staff_post(
        self, url: str, body: dict | None = None, user: CustomUser | None = None
    ) -> Any:
        return self.client_for(user or self.staff).post(url, body or {}, format="json")

    def test_confirm_writes_games_counters_winner_and_clears_report(self) -> None:
        season, match, a, b = self.reported(best_of=3)
        self.assert_code(self.staff_post(confirm_url(match)), 200)
        match.refresh_from_db()
        self.assertEqual(match.status, "completed")
        self.assertEqual(
            (match.team_a_wins, match.team_b_wins, match.winner_id), (2, 0, a.pk)
        )
        self.assertEqual(match.confirmed_by_id, self.staff.pk)
        self.assertIsNotNone(match.confirmed_at)
        self.assertEqual(
            list(
                SeasonGame.objects.filter(match=match).values_list(
                    "number", "winner_id"
                )
            ),
            [(1, a.pk), (2, a.pk)],
        )
        self.assert_invariant(season)
        log = SeasonLog.objects.get(
            season=season, action=SeasonLogAction.MATCH_CONFIRMED
        )
        self.assertEqual(log.details["before"]["status"], "reported")
        self.assertEqual(log.details["after"]["status"], "completed")

    def test_confirm_after_dispute_clears_fields(self) -> None:
        season, match, _, b = self.reported()
        self.captain(b).post(
            respond_url(match), {"agree": False, "reason": "no"}, format="json"
        )
        self.assert_code(self.staff_post(confirm_url(match)), 200)
        match.refresh_from_db()
        self.assertEqual(match.status, "completed")
        self.assert_invariant(season)

    def test_confirm_revalidates_against_current_teams(self) -> None:
        season, match, a, b = self.reported()
        stranger = make_team(season, make_org_member(self.org))
        SeasonMatch.objects.filter(pk=match.pk).update(
            reported_games=[
                {"winner_team_id": stranger.pk, "steam_match_id": None},
                {"winner_team_id": a.pk, "steam_match_id": None},
            ]
        )
        self.assert_code(self.staff_post(confirm_url(match)), 400, "invalid_result")
        match.refresh_from_db()
        self.assertEqual(match.status, "reported")
        self.assertFalse(SeasonGame.objects.filter(match=match).exists())

    def test_reject_back_to_scheduled(self) -> None:
        season, match, _, _ = self.reported()
        self.assert_code(self.staff_post(reject_url(match)), 200)
        match.refresh_from_db()
        self.assertEqual(match.status, "scheduled")
        self.assert_invariant(season)
        self.assertTrue(
            SeasonLog.objects.filter(action=SeasonLogAction.REPORT_REJECTED).exists()
        )

    def test_reject_withdrawn_team_becomes_forfeit(self) -> None:
        season, match, a, b = self.reported()
        withdraw_team(b, self.admin)
        match.refresh_from_db()
        self.assertEqual(match.status, "reported")
        self.assert_code(self.staff_post(reject_url(match)), 200)
        match.refresh_from_db()
        self.assertEqual(match.status, "forfeit")
        self.assertEqual((match.forfeit_by_id, match.winner_id), (b.pk, a.pk))
        self.assertEqual((match.team_a_wins, match.team_b_wins), (2, 0))
        self.assert_invariant(season)

    def test_staff_result_and_forfeit_sweep(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        a, b = self.teams_of(match)
        response = self.staff_post(result_url(match), games(a, b, steam=7812345678))
        self.assert_code(response, 200)
        match.refresh_from_db()
        self.assertEqual(
            (match.status, match.team_a_wins, match.team_b_wins, match.winner_id),
            ("completed", 1, 1, None),
        )
        self.assertEqual(
            list(
                SeasonGame.objects.filter(match=match).values_list(
                    "steam_match_id", flat=True
                )
            ),
            [7812345678, 7812345678],
        )
        other = SeasonMatch.objects.filter(
            season=season, status="scheduled", team_b__isnull=False
        ).first()
        assert other is not None
        self.assert_code(
            self.staff_post(result_url(other), {"forfeit_by": other.team_a_id}), 200
        )
        other.refresh_from_db()
        self.assertEqual(
            (other.status, other.team_a_wins, other.team_b_wins, other.winner_id),
            ("forfeit", 0, 2, other.team_b_id),
        )
        self.assertEqual(other.forfeit_by_id, other.team_a_id)
        self.assert_invariant(season)

    def test_double_forfeit(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        self.assert_code(
            self.staff_post(result_url(match), {"double_forfeit": True}), 200
        )
        match.refresh_from_db()
        self.assertEqual(
            (match.status, match.double_forfeit, match.winner_id, match.forfeit_by_id),
            ("forfeit", True, None, None),
        )
        self.assertEqual((match.team_a_wins, match.team_b_wins), (0, 0))
        self.assert_invariant(season)

    def test_staff_overwrite_completed_refused_admin_correction_allowed(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        a, b = self.teams_of(match)
        self.assert_code(self.staff_post(result_url(match), games(a, a)), 200)
        self.assert_code(self.staff_post(result_url(match), games(b, b)), 403)
        match.refresh_from_db()
        self.assertEqual(match.winner_id, a.pk)
        response = self.staff_post(result_url(match), games(b, b), user=self.admin)
        self.assert_code(response, 200)
        match.refresh_from_db()
        self.assertEqual((match.winner_id, match.team_b_wins), (b.pk, 2))
        self.assertEqual(
            list(
                SeasonGame.objects.filter(match=match).values_list(
                    "winner_id", flat=True
                )
            ),
            [b.pk, b.pk],
        )
        self.assert_code(
            self.staff_post(result_url(match), {"forfeit_by": b.pk}, user=self.admin),
            200,
        )
        match.refresh_from_db()
        self.assertEqual((match.status, match.winner_id), ("forfeit", a.pk))
        self.assertTrue(
            SeasonLog.objects.filter(action=SeasonLogAction.MATCH_CORRECTED).exists()
        )
        self.assert_invariant(season)

    def test_regular_correction_refused_after_playoffs(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        a, b = self.teams_of(match)
        self.assert_code(self.staff_post(result_url(match), games(a, a)), 200)
        Season.objects.filter(pk=season.pk).update(status="playoffs")
        self.assert_code(
            self.staff_post(result_url(match), games(b, b), user=self.admin),
            400,
            "bracket_locked",
        )
        match.refresh_from_db()
        self.assertEqual(match.winner_id, a.pk)

    def test_admin_cancel_regular_only(self) -> None:
        season, teams = self.started()
        match = self.first_match(season)
        response = self.staff_post(
            cancel_url(match), {"reason": "server outage"}, user=self.admin
        )
        self.assert_code(response, 200)
        match.refresh_from_db()
        self.assertEqual(match.status, "cancelled")
        log = SeasonLog.objects.get(action=SeasonLogAction.MATCH_CANCELLED)
        self.assertEqual(log.details["reason"], "server outage")
        self.assert_code(
            self.staff_post(cancel_url(match), {"reason": "again"}, user=self.admin),
            400,
            "match_closed",
        )
        playoff = make_match(
            season, teams[0], teams[1], stage="playoff", round=1, position=1
        )
        self.assert_code(
            self.staff_post(cancel_url(playoff), {"reason": "x"}, user=self.admin),
            400,
            "bracket_locked",
        )
        playoff.refresh_from_db()
        self.assertEqual(playoff.status, "scheduled")

    def test_staff_cannot_cancel_match(self) -> None:
        season, _ = self.started()
        match = self.first_match(season)
        self.assert_code(self.staff_post(cancel_url(match), {"reason": "x"}), 403)
        match.refresh_from_db()
        self.assertEqual(match.status, "scheduled")

    def test_conflict_of_interest_staff_on_team_and_on_withdrawn_roster(self) -> None:
        season, match, a, b = self.reported()
        SeasonTeamMember.objects.create(team=a, user=self.staff, role="substitute")
        self.assertTrue(has_conflict(self.staff, match))
        for url in (confirm_url(match), reject_url(match)):
            with self.subTest(url=url):
                self.assert_code(self.staff_post(url), 403, "conflict_of_interest")
        self.assert_code(
            self.staff_post(result_url(match), games(b, b)), 403, "conflict_of_interest"
        )

        withdrawn_staff = make_org_member(self.org)
        self.league.staff.add(withdrawn_staff)
        SeasonTeamMember.objects.create(team=b, user=withdrawn_staff, role="substitute")
        withdraw_team(b, self.admin)
        self.assertTrue(has_conflict(withdrawn_staff, match))
        self.assert_code(
            self.staff_post(confirm_url(match), user=withdrawn_staff),
            403,
            "conflict_of_interest",
        )
        match.refresh_from_db()
        self.assertEqual(match.status, "reported")

        SeasonTeamMember.objects.create(team=a, user=self.admin, role="substitute")
        self.assertTrue(has_conflict(self.admin, match))
        self.assert_code(self.staff_post(confirm_url(match), user=self.admin), 200)

    def test_conflict_ignores_other_departures(self) -> None:
        _, match, a, _ = self.reported()
        SeasonTeamMember.objects.create(
            team=a, user=self.staff, role="player", active=False, left_reason="removed"
        )
        self.assertFalse(has_conflict(self.staff, match))
        self.assert_code(self.staff_post(confirm_url(match)), 200)

    def test_result_storage_invariant(self) -> None:
        flows: dict[str, Callable[[SeasonMatch, SeasonTeam, SeasonTeam], Any]] = {
            "reject": lambda m, a, b: self.staff_post(reject_url(m)),
            "confirm": lambda m, a, b: self.staff_post(confirm_url(m)),
            "result": lambda m, a, b: self.staff_post(result_url(m), games(b, b)),
            "withdrawal": lambda m, a, b: (
                withdraw_team(b, self.admin),
                self.staff_post(reject_url(m)),
            ),
            "cancel": lambda m, a, b: self.staff_post(
                cancel_url(m), {"reason": "void"}, user=self.admin
            ),
        }
        for name, flow in flows.items():
            with self.subTest(flow=name):
                season, match, a, b = self.reported()
                self.captain(b).post(
                    respond_url(match),
                    {"agree": False, "reason": "disputed"},
                    format="json",
                )
                flow(match, a, b)
                match.refresh_from_db()
                self.assertNotEqual(match.status, "reported")
                self.assert_invariant(season)

    def test_malformed_result_payloads_rejected(self) -> None:
        season, teams = self.started(match_best_of=3)
        match = self.first_match(season)
        a, b = self.teams_of(match)
        third = next(t for t in teams if t.pk not in {a.pk, b.pk})
        bad: list[dict[str, Any]] = [
            {"games": []},
            {},
            games(a, b, a, b),
            games(a, third),
            games(a, a, steam=-5),
            {"games": [{"winner_team_id": a.pk, "steam_match_id": "abc"}] * 2},
            {"games": [{"winner_team_id": a.pk, "steam_match_id": 1.5}] * 2},
            {**games(a, a), "forfeit_by": a.pk},
            {"forfeit_by": third.pk},
            {"forfeit_by": a.pk, "double_forfeit": True},
            {"games": "nope"},
        ]
        for body in bad:
            with self.subTest(body=body):
                self.assert_code(
                    self.staff_post(result_url(match), body), 400, "invalid_result"
                )
        for body in ({"games": []}, games(a, third), games(a, a, steam=-1)):
            with self.subTest(report=body):
                self.assert_code(
                    self.captain(a).post(report_url(match), body, format="json"),
                    400,
                    "invalid_result",
                )
        match.refresh_from_db()
        self.assertEqual(match.status, "scheduled")
        self.assertIsNone(match.reported_games)
        self.assertFalse(SeasonGame.objects.filter(match=match).exists())

    def test_oversized_strings_rejected(self) -> None:
        _, match, a, b = self.reported()
        response = self.captain(b).post(
            respond_url(match), {"agree": False, "reason": "x" * 501}, format="json"
        )
        self.assert_code(response, 400, "too_long")
        response = self.staff_post(
            cancel_url(match), {"reason": "y" * 501}, user=self.admin
        )
        self.assert_code(response, 400, "too_long")
        match.refresh_from_db()
        self.assertEqual((match.status, match.report_response), ("reported", ""))
        self.assertEqual(match.report_dispute_reason, "")


class CompletionTest(ResultsBase):
    def finish_rr(self, season: Season) -> None:
        rounds = SeasonMatch.objects.filter(season=season).values_list(
            "round", flat=True
        )
        for round_n in sorted(set(rounds)):
            complete_round(season, round_n)

    def test_regular_season_to_completed_with_playoff_size_zero(self) -> None:
        season, _ = self.started(5)
        self.finish_rr(season)
        done = transition(season, "completed", self.admin)
        self.assertEqual(done.status, "completed")

    def test_regular_to_completed_refused_with_playoffs(self) -> None:
        season, _ = self.started(4, playoff_size=2)
        self.finish_rr(season)
        with self.assertRaises(ValidationError) as ctx:
            transition(season, "completed", self.admin)
        self.assertEqual(ctx.exception.detail["code"], "bad_transition")

    def test_regular_to_completed_refused_with_open_matches(self) -> None:
        season, _ = self.started(4)
        complete_round(season, 1)
        response = self.client_for(self.admin).post(
            f"/api/seasons/{season.pk}/transition/", {"to": "completed"}, format="json"
        )
        self.assert_code(response, 400, "matches_open")
        season.refresh_from_db()
        self.assertEqual(season.status, "regular_season")

    def test_swiss_regular_to_completed_refused_between_rounds(self) -> None:
        season, _ = self.started(4, format="swiss", swiss_rounds=3)
        complete_round(season, 1)
        response = self.client_for(self.admin).post(
            f"/api/seasons/{season.pk}/transition/", {"to": "completed"}, format="json"
        )
        self.assert_code(response, 400, "rounds_remaining")

    def test_two_division_swiss_with_empty_division_completes(self) -> None:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=3
        )
        second = Division.objects.create(season=season, name="Lower", order=1)
        lower = [
            make_team(season, make_org_member(self.org), division=second)
            for _ in range(4)
        ]
        start_season(season)
        season.refresh_from_db()
        complete_round(season, 1)
        for team in lower:
            withdraw_team(team, self.admin)
        for round_n in (2, 3):
            created = generate_next_swiss_round(
                season, self.admin, expected_round=round_n
            )
            self.assertTrue(created)
            self.assertEqual(
                {m.division_id for m in created},
                {season.divisions.get(is_default=True).pk},
            )
            complete_round(season, round_n)
        done = transition(season, "completed", self.admin)
        self.assertEqual(done.status, "completed")


class MatchViewerTest(ResultsBase):
    def viewer_of(self, match: SeasonMatch, user: CustomUser | None) -> dict[str, bool]:
        data = self.client_for(user).get(match_url(match)).json()
        return data["viewer"]

    def test_match_viewer_can_staff_respects_conflict_of_interest(self) -> None:
        season, match, a, b = self.reported()
        conflicted = make_org_member(self.org)
        self.league.staff.add(conflicted)
        SeasonTeamMember.objects.create(team=a, user=conflicted, role="substitute")
        withdrawn_staff = make_org_member(self.org)
        self.league.staff.add(withdrawn_staff)
        SeasonTeamMember.objects.create(team=b, user=withdrawn_staff, role="substitute")
        withdraw_team(b, self.admin)
        cases: dict[str, tuple[CustomUser | None, bool]] = {
            "admin": (self.admin, True),
            "staff": (self.staff, True),
            "conflicted": (conflicted, False),
            "withdrawn_roster": (withdrawn_staff, False),
            "anon": (None, False),
            "captain": (a.captain, False),
        }
        for name, (user, expected) in cases.items():
            with self.subTest(viewer=name):
                self.assertEqual(self.viewer_of(match, user)["can_staff"], expected)
        listed = (
            self.client_for(conflicted).get(f"/api/seasons/{season.pk}/matches/").json()
        )
        row = next(r for r in listed if r["pk"] == match.pk)
        self.assertFalse(row["viewer"]["can_staff"])
        for user, expected in ((conflicted, 403), (self.staff, 200)):
            response = self.client_for(user).post(confirm_url(match), {}, format="json")
            self.assertEqual(response.status_code, expected, response.content)

    def assert_flag_matches(
        self,
        match: SeasonMatch,
        user: CustomUser | None,
        flag: str,
        post: Callable[[APIClient], Any],
    ) -> bool:
        shown = self.viewer_of(match, user)[flag]
        response = post(self.client_for(user))
        self.assertEqual(shown, response.status_code == 200, (flag, response.content))
        return shown

    def test_match_viewer_can_report_can_respond(self) -> None:
        season, teams = self.started()
        match = self.first_match(season)
        a, b = self.teams_of(match)
        third = next(t for t in teams if t.pk not in {a.pk, b.pk})
        report_body = games(a, a)

        def do_report(c: APIClient) -> Any:
            return c.post(report_url(match), report_body, format="json")

        def do_respond(c: APIClient) -> Any:
            return c.post(respond_url(match), {"agree": True}, format="json")

        SeasonMatch.objects.filter(pk=match.pk).update(
            scheduled_at=timezone.now() + timedelta(hours=3)
        )
        for user in (a.captain, b.captain, third.captain, self.staff, None):
            self.assertFalse(
                self.assert_flag_matches(match, user, "can_report", do_report)
            )
        SeasonMatch.objects.filter(pk=match.pk).update(
            scheduled_at=timezone.now() - timedelta(hours=1)
        )
        for user in (third.captain, self.staff, self.admin, None):
            self.assertFalse(
                self.assert_flag_matches(match, user, "can_report", do_report)
            )
        for user in (a.captain, b.captain):
            self.assertFalse(
                self.assert_flag_matches(match, user, "can_respond", do_respond)
            )
        self.assertTrue(
            self.assert_flag_matches(match, a.captain, "can_report", do_report)
        )
        for user in (a.captain, b.captain):
            self.assertFalse(
                self.assert_flag_matches(match, user, "can_report", do_report)
            )
        for user in (a.captain, third.captain, self.staff, None):
            self.assertFalse(
                self.assert_flag_matches(match, user, "can_respond", do_respond)
            )
        self.assertTrue(
            self.assert_flag_matches(match, b.captain, "can_respond", do_respond)
        )
        self.assertFalse(
            self.assert_flag_matches(match, b.captain, "can_respond", do_respond)
        )

    def test_report_fields_redacted(self) -> None:
        season, match, a, b = self.reported()
        self.captain(b).post(
            respond_url(match), {"agree": False, "reason": "lag"}, format="json"
        )
        third = make_team(season, make_org_member(self.org))
        for user, shown in (
            (a.captain, True),
            (b.captain, True),
            (self.staff, True),
            (third.captain, False),
            (None, False),
        ):
            with self.subTest(user=user):
                data = self.client_for(user).get(match_url(match)).json()
                if shown:
                    self.assertEqual(data["reported_by_team_id"], a.pk)
                    self.assertEqual(data["report_response"], "disputed")
                    self.assertEqual(data["report_dispute_reason"], "lag")
                else:
                    for field in REDACTED_FIELDS:
                        self.assertIsNone(data[field])
                self.assertIsNotNone(data["reported_games"])
