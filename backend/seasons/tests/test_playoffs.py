from datetime import timedelta
from typing import Any

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from seasons.engine.slots import default_slot, next_weekly_slot_after
from seasons.models import (
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonTeam,
)
from seasons.services.lifecycle import transition
from seasons.services.standings import division_standings
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import complete_round, make_match, round_slot
from seasons.tests.test_permissions_matrix import (
    cancel_url,
    confirm_url,
    match_url,
    propose_url,
    report_url,
    result_url,
    schedule_url,
    seasons_url,
    transition_url,
)
from seasons.tests.test_results_api import ResultsBase, games


def playoffs_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/playoffs/generate/"


class PlayoffBase(ResultsBase):
    def finish_regular(self, season: Season) -> None:
        rounds = SeasonMatch.objects.filter(season=season, stage="regular").values_list(
            "round", flat=True
        )
        for round_n in sorted(set(rounds)):
            complete_round(season, round_n)

    def to_playoffs(
        self, teams: int = 4, size: int = 4, **overrides: Any
    ) -> tuple[Season, list[SeasonTeam]]:
        season, built = self.started(teams, playoff_size=size, **overrides)
        self.finish_regular(season)
        transition(season, "playoffs", self.admin)
        season.refresh_from_db()
        return season, built

    def playoff(self, season: Season, round_n: int, position: int) -> SeasonMatch:
        return SeasonMatch.objects.select_related("team_a", "team_b").get(
            season=season, stage="playoff", round=round_n, position=position
        )

    def staff_post(self, url: str, body: dict | None = None, user: Any = None) -> Any:
        return self.client_for(user or self.staff).post(url, body or {}, format="json")

    def win(self, match: SeasonMatch, team: SeasonTeam | None) -> Any:
        assert team is not None
        return self.staff_post(result_url(match), games(team, team))

    def admin_post(self, url: str, body: dict | None = None) -> Any:
        return self.staff_post(url, body, user=self.admin)

    def draw(self, match: SeasonMatch) -> None:
        match.status = "completed"
        match.team_a_wins = match.team_b_wins = 1
        match.winner = None
        match.save()

    def decisive(self, match: SeasonMatch, winner_is_a: bool) -> None:
        match.status = "completed"
        match.team_a_wins, match.team_b_wins = (2, 0) if winner_is_a else (0, 2)
        match.winner_id = match.team_a_id if winner_is_a else match.team_b_id
        match.save()

    def bye_team_wins_once(self, season: Season) -> SeasonTeam:
        bye = SeasonMatch.objects.get(season=season, round=7, team_b__isnull=True)
        star = bye.team_a
        assert star is not None
        beaten = False
        for match in SeasonMatch.objects.filter(
            season=season, stage="regular", status="scheduled"
        ):
            if not beaten and star.pk in (match.team_a_id, match.team_b_id):
                self.decisive(match, match.team_a_id == star.pk)
                beaten = True
            else:
                self.draw(match)
        return star


class BracketGenerationTest(PlayoffBase):
    def test_transition_generates_bracket_seeded_from_active_teams(self) -> None:
        season, teams = self.started(5, playoff_size=4)
        complete_round(season, 1)
        division = season.divisions.get(is_default=True)
        leader = division_standings(season, division, timezone.now())[0].team_id
        withdraw_team(SeasonTeam.objects.get(pk=leader), self.admin)
        self.finish_regular(season)
        transition(season, "playoffs", self.admin)
        season.refresh_from_db()
        self.assertEqual(season.status, "playoffs")
        rows = division_standings(season, division, timezone.now())
        seeds = [r.team_id for r in rows if not r.withdrawn][:4]
        self.assertNotIn(leader, seeds)
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        final = self.playoff(season, 2, 1)
        self.assertEqual((semi1.team_a_id, semi1.team_b_id), (seeds[0], seeds[3]))
        self.assertEqual((semi2.team_a_id, semi2.team_b_id), (seeds[1], seeds[2]))
        self.assertEqual((semi1.next_match_id, semi1.next_slot), (final.pk, "a"))
        self.assertEqual((semi2.next_match_id, semi2.next_slot), (final.pk, "b"))
        self.assertIsNone(final.team_a_id)
        self.assertIsNone(final.team_b_id)
        self.assertIsNone(final.next_match_id)
        self.assertEqual({semi1.best_of, final.best_of}, {season.playoff_best_of})
        self.assertEqual(SeasonMatch.objects.filter(stage="playoff").count(), 3)

    def test_playoff_default_slots(self) -> None:
        season, _ = self.started(4, playoff_size=4)
        self.finish_regular(season)
        early = round_slot(3)
        transition(season, "playoffs", self.admin, now=early)
        semi, final = self.playoff(season, 1, 1), self.playoff(season, 2, 1)
        self.assertEqual(semi.default_slot_at, round_slot(4))
        self.assertEqual(semi.scheduled_at, round_slot(4))
        self.assertEqual(final.default_slot_at, round_slot(5))

        late_season, _ = self.started(4, playoff_size=2)
        self.finish_regular(late_season)
        now = timezone.now()
        transition(late_season, "playoffs", self.admin, now=now)
        expected = next_weekly_slot_after(now, 0, late_season.match_time, "UTC")
        self.assertGreater(expected, round_slot(4))
        self.assertEqual(self.playoff(late_season, 1, 1).default_slot_at, expected)
        self.assertEqual(
            default_slot(expected, 2, 0, late_season.match_time, "UTC"),
            expected + timedelta(weeks=1),
        )

    def test_playoff_seeding_counts_unopened_bye_when_rr_finished_early(self) -> None:
        season, _ = self.started(7, playoff_size=2)
        star = self.bye_team_wins_once(season)
        before_bye = round_slot(7) - timedelta(days=1)
        transition(season, "playoffs", self.admin, now=before_bye)
        final = self.playoff(season, 1, 1)
        self.assertEqual(final.team_a_id, star.pk)

    def test_regular_to_playoffs_refused_with_rounds_remaining(self) -> None:
        season, _ = self.started(4, playoff_size=2, format="swiss", swiss_rounds=3)
        complete_round(season, 1)
        response = self.client_for(self.admin).post(
            transition_url(season), {"to": "playoffs"}, format="json"
        )
        self.assert_code(response, 400, "rounds_remaining")
        self.assertFalse(SeasonMatch.objects.filter(stage="playoff").exists())

    def test_regular_to_playoffs_refused_without_playoffs(self) -> None:
        season, _ = self.started(4)
        self.finish_regular(season)
        with self.assertRaises(ValidationError) as ctx:
            transition(season, "playoffs", self.admin)
        self.assertEqual(ctx.exception.detail["code"], "bad_transition")

    def test_playoffs_unbuildable_after_withdrawals_then_lower_size(self) -> None:
        season, teams = self.started(4, playoff_size=4)
        complete_round(season, 1)
        withdraw_team(teams[0], self.admin)
        self.finish_regular(season)
        client = self.client_for(self.admin)
        response = client.post(
            transition_url(season), {"to": "playoffs"}, format="json"
        )
        self.assert_code(response, 400, "playoffs_unbuildable")
        self.assertFalse(SeasonMatch.objects.filter(stage="playoff").exists())
        response = client.patch(
            f"/api/seasons/{season.pk}/", {"playoff_size": 2}, format="json"
        )
        self.assert_code(response, 200)
        response = client.post(
            transition_url(season), {"to": "playoffs"}, format="json"
        )
        self.assert_code(response, 200)
        final = self.playoff(season, 1, 1)
        self.assertNotIn(teams[0].pk, (final.team_a_id, final.team_b_id))

    def test_generate_endpoint_retry_same_preconditions(self) -> None:
        season, _ = self.started(4, playoff_size=2)
        complete_round(season, 1)
        self.assert_code(self.admin_post(playoffs_url(season)), 400, "matches_open")
        self.finish_regular(season)
        self.assert_code(self.staff_post(playoffs_url(season)), 403)
        response = self.admin_post(playoffs_url(season))
        self.assert_code(response, 201)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["stage"], "playoff")
        season.refresh_from_db()
        self.assertEqual(season.status, "playoffs")
        self.assert_code(
            self.admin_post(playoffs_url(season)), 400, "already_generated"
        )
        self.assertEqual(SeasonMatch.objects.filter(stage="playoff").count(), 1)


class AdvancementTest(PlayoffBase):
    def test_advance_on_completed_and_forfeit(self) -> None:
        season, _ = self.to_playoffs()
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        self.assert_code(self.win(semi1, semi1.team_b), 200)
        final = self.playoff(season, 2, 1)
        self.assertEqual((final.team_a_id, final.team_b_id), (semi1.team_b_id, None))
        response = self.staff_post(result_url(semi2), {"forfeit_by": semi2.team_a_id})
        self.assert_code(response, 200)
        final.refresh_from_db()
        self.assertEqual(
            (final.team_a_id, final.team_b_id), (semi1.team_b_id, semi2.team_b_id)
        )
        self.assertEqual(final.status, "scheduled")

    def test_winner_changing_correction_rewrites_slot_and_supersedes_proposal(
        self,
    ) -> None:
        season, _ = self.to_playoffs()
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        self.win(semi1, semi1.team_a)
        self.win(semi2, semi2.team_a)
        final = self.playoff(season, 2, 1)
        assert final.team_a is not None
        proposal = RescheduleProposal.objects.create(
            match=final,
            proposed_by_team=final.team_a,
            proposed_at=final.scheduled_at + timedelta(days=1),
        )
        self.assert_code(
            self.admin_post(result_url(semi1), games(*[semi1.team_b] * 2)), 200
        )
        final.refresh_from_db()
        proposal.refresh_from_db()
        self.assertEqual(final.team_a_id, semi1.team_b_id)
        self.assertEqual(final.team_b_id, semi2.team_a_id)
        self.assertEqual(proposal.status, "superseded")

    def test_correction_refused_when_next_reported(self) -> None:
        season, _ = self.to_playoffs()
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        self.win(semi1, semi1.team_a)
        self.win(semi2, semi2.team_a)
        SeasonMatch.objects.filter(pk=self.playoff(season, 2, 1).pk).update(
            status="reported",
            reported_games=[{"winner_team_id": semi1.team_a_id}] * 2,
            reported_by_team=semi1.team_a,
        )
        response = self.admin_post(result_url(semi1), games(*[semi1.team_b] * 2))
        self.assert_code(response, 400, "bracket_locked")
        semi1.refresh_from_db()
        self.assertEqual(semi1.winner_id, semi1.team_a_id)

    def test_final_correction_allowed_in_playoffs_refused_after_completed(
        self,
    ) -> None:
        season, _ = self.to_playoffs(2, 2)
        final = self.playoff(season, 1, 1)
        self.win(final, final.team_a)
        self.assert_code(
            self.admin_post(result_url(final), games(*[final.team_b] * 2)), 200
        )
        final.refresh_from_db()
        self.assertEqual(final.winner_id, final.team_b_id)
        transition(season, "completed", self.admin)
        response = self.admin_post(result_url(final), games(*[final.team_a] * 2))
        self.assert_code(response, 400, "bracket_locked")
        final.refresh_from_db()
        self.assertEqual(final.winner_id, final.team_b_id)
        listed = self.client_for(None).get(seasons_url(self.league)).json()
        self.assertEqual(listed["results"][0]["champion"]["pk"], final.team_b_id)


class PlayoffWithdrawalTest(PlayoffBase):
    def test_withdrawal_forfeits_unplayed_playoff_match(self) -> None:
        season, _ = self.to_playoffs()
        semi1 = self.playoff(season, 1, 1)
        assert semi1.team_a is not None
        withdraw_team(semi1.team_a, self.admin)
        semi1.refresh_from_db()
        self.assertEqual(semi1.status, "forfeit")
        self.assertEqual(semi1.forfeit_by_id, semi1.team_a_id)
        self.assertEqual(semi1.winner_id, semi1.team_b_id)
        self.assertEqual((semi1.team_a_wins, semi1.team_b_wins), (0, 2))
        final = self.playoff(season, 2, 1)
        self.assertEqual(final.team_a_id, semi1.team_b_id)
        self.assertEqual(final.status, "scheduled")

    def test_withdrawn_team_confirmed_report_forfeits_next_match(self) -> None:
        season, _ = self.to_playoffs()
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        self.win(semi2, semi2.team_a)
        SeasonMatch.objects.filter(pk=semi1.pk).update(
            status="reported",
            reported_games=[{"winner_team_id": semi1.team_a_id}] * 2,
            reported_by_team=semi1.team_a,
        )
        assert semi1.team_a is not None
        withdraw_team(semi1.team_a, self.admin)
        semi1.refresh_from_db()
        self.assertEqual(semi1.status, "reported")
        self.assert_code(self.staff_post(confirm_url(semi1)), 200)
        semi1.refresh_from_db()
        self.assertEqual(
            (semi1.status, semi1.winner_id), ("completed", semi1.team_a_id)
        )
        final = self.playoff(season, 2, 1)
        self.assertEqual(final.status, "forfeit")
        self.assertEqual(final.forfeit_by_id, semi1.team_a_id)
        self.assertEqual(final.winner_id, semi2.team_a_id)
        transition(season, "completed", self.admin)

    def test_two_withdrawn_teams_higher_seed_advances(self) -> None:
        season, _ = self.to_playoffs()
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        seed1, seed2 = semi1.team_a, semi2.team_a
        assert seed1 is not None and seed2 is not None
        for semi, team in ((semi1, seed1), (semi2, seed2)):
            SeasonMatch.objects.filter(pk=semi.pk).update(
                status="reported",
                reported_games=[{"winner_team_id": team.pk}] * 2,
                reported_by_team=team,
            )
            withdraw_team(team, self.admin)
        self.assert_code(self.staff_post(confirm_url(semi1)), 200)
        final = self.playoff(season, 2, 1)
        self.assertEqual((final.status, final.team_a_id), ("scheduled", seed1.pk))
        self.assert_code(self.staff_post(confirm_url(semi2)), 200)
        final.refresh_from_db()
        self.assertEqual(final.status, "forfeit")
        self.assertEqual(final.forfeit_by_id, seed2.pk)
        self.assertEqual(final.winner_id, seed1.pk)
        transition(season, "completed", self.admin)
        listed = self.client_for(None).get(seasons_url(self.league)).json()
        champion = listed["results"][0]["champion"]
        self.assertEqual((champion["pk"], champion["status"]), (seed1.pk, "withdrawn"))


class CompletionTest(PlayoffBase):
    def test_playoffs_to_completed_needs_final_winner(self) -> None:
        season, _ = self.to_playoffs()
        response = self.client_for(self.admin).post(
            transition_url(season), {"to": "completed"}, format="json"
        )
        self.assert_code(response, 400, "matches_open")
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        self.win(semi1, semi1.team_a)
        self.win(semi2, semi2.team_b)
        with self.assertRaises(ValidationError):
            transition(season, "completed", self.admin)
        final = self.playoff(season, 2, 1)
        self.win(final, final.team_b)
        self.assertEqual(
            transition(season, "completed", self.admin).status, "completed"
        )

    def test_champion_on_list(self) -> None:
        season, _ = self.to_playoffs(2, 2)
        listed = self.client_for(None).get(seasons_url(self.league)).json()
        self.assertIsNone(listed["results"][0]["champion"])
        final = self.playoff(season, 1, 1)
        self.win(final, final.team_b)
        transition(season, "completed", self.admin)
        listed = self.client_for(None).get(seasons_url(self.league)).json()
        self.assertEqual(listed["results"][0]["champion"]["pk"], final.team_b_id)

        flat, _ = self.started(4)
        self.finish_regular(flat)
        transition(flat, "completed", self.admin)
        top = division_standings(
            flat, flat.divisions.get(is_default=True), timezone.now()
        )[0]
        listed = self.client_for(None).get(seasons_url(self.league)).json()
        entry = next(s for s in listed["results"] if s["pk"] == flat.pk)
        self.assertEqual(entry["champion"]["pk"], top.team_id)

    def test_champion_counts_unopened_bye_with_playoff_size_zero(self) -> None:
        season, _ = self.started(7)
        star = self.bye_team_wins_once(season)
        transition(
            season, "completed", self.admin, now=round_slot(7) - timedelta(days=1)
        )
        listed = self.client_for(None).get(seasons_url(self.league)).json()
        self.assertEqual(listed["results"][0]["champion"]["pk"], star.pk)

    def test_cancel_from_playoffs_cancels_open_playoff_matches(self) -> None:
        season, _ = self.to_playoffs()
        semi1, semi2 = self.playoff(season, 1, 1), self.playoff(season, 1, 2)
        self.win(semi1, semi1.team_a)
        SeasonMatch.objects.filter(pk=semi2.pk).update(
            status="reported",
            reported_games=[{"winner_team_id": semi2.team_a_id}] * 2,
            reported_by_team=semi2.team_a,
        )
        final = self.playoff(season, 2, 1)
        assert final.team_a is not None
        proposal = RescheduleProposal.objects.create(
            match=final,
            proposed_by_team=final.team_a,
            proposed_at=final.scheduled_at + timedelta(days=1),
        )
        transition(season, "cancelled", self.admin)
        statuses = dict(
            SeasonMatch.objects.filter(stage="playoff").values_list("pk", "status")
        )
        self.assertEqual(
            statuses,
            {semi1.pk: "completed", semi2.pk: "cancelled", final.pk: "cancelled"},
        )
        semi2.refresh_from_db()
        self.assertIsNone(semi2.reported_games)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "superseded")
        self.assertTrue(
            SeasonMatch.objects.filter(
                season=season, stage="regular", status="completed"
            ).exists()
        )


class PlayoffMatchActionsTest(PlayoffBase):
    def test_reschedule_semifinal_window_uses_own_anchor(self) -> None:
        season, _ = self.to_playoffs()
        semi = self.playoff(season, 1, 1)
        assert semi.default_slot_at is not None and semi.team_a is not None
        client = self.client_for(semi.team_a.captain)
        regular_anchor = round_slot(4)
        response = client.post(
            propose_url(semi),
            {"proposed_at": (regular_anchor + timedelta(days=1)).isoformat()},
            format="json",
        )
        self.assert_code(response, 400, "window_violation")
        response = client.post(
            propose_url(semi),
            {"proposed_at": (semi.default_slot_at + timedelta(days=2)).isoformat()},
            format="json",
        )
        self.assert_code(response, 201)

    def test_cancel_playoff_match_refused(self) -> None:
        season, _ = self.to_playoffs()
        semi = self.playoff(season, 1, 1)
        self.assert_code(
            self.admin_post(cancel_url(semi), {"reason": "x"}), 400, "bracket_locked"
        )
        semi.refresh_from_db()
        self.assertEqual(semi.status, "scheduled")

    def test_half_filled_playoff_match_refuses_every_action(self) -> None:
        season, teams = self.started(4)
        past = timezone.now() - timedelta(hours=1)
        one = make_match(
            season,
            teams[0],
            None,
            stage="playoff",
            round=1,
            position=1,
            scheduled_at=past,
            default_slot_at=past + timedelta(days=2),
        )
        empty = make_match(
            season,
            None,
            None,
            stage="playoff",
            round=2,
            position=1,
            scheduled_at=past,
            default_slot_at=past,
            division=season.divisions.get(is_default=True),
        )
        captain = self.client_for(teams[0].captain)
        soon = (timezone.now() + timedelta(days=2)).isoformat()
        for match in (one, empty):
            with self.subTest(match=match.pk):
                self.assert_code(
                    self.staff_post(result_url(match), games(teams[0], teams[0])),
                    400,
                    "match_not_ready",
                )
                self.assert_code(
                    self.staff_post(confirm_url(match)), 400, "match_not_ready"
                )
                self.assert_code(
                    self.client_for(self.staff).put(
                        schedule_url(match), {"scheduled_at": soon}, format="json"
                    ),
                    400,
                    "match_not_ready",
                )
                self.assert_code(
                    self.admin_post(cancel_url(match), {"reason": "x"}),
                    400,
                    "match_not_ready",
                )
                for user in (None, teams[0].captain, self.staff, self.admin):
                    flags = self.client_for(user).get(match_url(match)).json()["viewer"]
                    self.assertFalse(any(flags.values()), flags)
        self.assert_code(
            captain.post(report_url(one), games(teams[0], teams[0]), format="json"),
            400,
            "match_not_ready",
        )
        self.assert_code(
            captain.post(propose_url(one), {"proposed_at": soon}, format="json"),
            400,
            "match_not_ready",
        )
        self.assertEqual(
            set(
                SeasonMatch.objects.filter(stage="playoff").values_list(
                    "status", flat=True
                )
            ),
            {"scheduled"},
        )
