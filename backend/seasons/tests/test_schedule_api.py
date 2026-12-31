from datetime import UTC, datetime, timedelta
from typing import Any

from django.db.models import Q
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from seasons.engine.slots import next_weekly_slot_after
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonTeam,
)
from seasons.services.reschedule import supersede_pending
from seasons.services.schedule import (
    division_current_round,
    generate_next_swiss_round,
    served_played_pairs,
)
from seasons.services.standings import division_standings
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_match,
    make_org_league,
    make_org_member,
    make_team,
    round_slot,
    start_season,
)
from seasons.tests.test_permissions_matrix import (
    generate_url,
    match_url,
    season_url,
    seasons_url,
    team_url,
    teams_url,
    withdraw_url,
)


def matches_url(season: Season, query: str = "") -> str:
    return f"/api/seasons/{season.pk}/matches/{query}"


def during(round_n: int) -> datetime:
    return round_slot(round_n) + timedelta(hours=1)


class ScheduleApiBase(TestCase):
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

    def assert_code(self, response: Any, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()["code"], code)

    def started(self, teams: int, **overrides: Any) -> tuple[Season, list[SeasonTeam]]:
        season, built = make_closed_season(self.org, self.league, teams, **overrides)
        start_season(season)
        season.refresh_from_db()
        return season, built


class CurrentRoundTest(ScheduleApiBase):
    def test_rr_current_round_time_based(self) -> None:
        season, _ = self.started(7)
        division = season.divisions.get(is_default=True)
        bye = SeasonMatch.objects.get(season=season, round=4, team_b__isnull=True)
        quitter = bye.team_a
        assert quitter is not None
        withdraw_team(quitter, None, now=during(2))
        bye.refresh_from_db()
        self.assertEqual(bye.status, "cancelled")
        other = (
            SeasonMatch.objects.filter(season=season, round=6, status="scheduled")
            .exclude(team_a=quitter)
            .exclude(team_b=quitter)
            .first()
        )
        assert other is not None
        SeasonMatch.objects.filter(pk=other.pk).update(status="cancelled")

        self.assertEqual(division_current_round(season, division, during(2)), 2)
        rows = {r.team_id: r for r in division_standings(season, division, during(2))}
        self.assertEqual(rows[quitter.pk].byes, 0)
        self.assertEqual(sum(r.byes for r in rows.values()), 2)

        victim_match = SeasonMatch.objects.get(
            season=season, round=5, status="forfeit", forfeit_by=quitter
        )
        victim = (
            victim_match.team_b_id
            if victim_match.team_a_id == quitter.pk
            else victim_match.team_a_id
        )
        self.assertEqual(division_current_round(season, division, during(4)), 4)
        before = {r.team_id: r for r in division_standings(season, division, during(4))}
        after = {r.team_id: r for r in division_standings(season, division, during(5))}
        self.assertEqual(after[victim].wins - before[victim].wins, 1)
        self.assertEqual(division_current_round(season, division, during(5)), 5)

    def test_season_list_current_round_and_total_rounds(self) -> None:
        now = timezone.now()
        closed, _ = make_closed_season(self.org, self.league, 4, start=now)
        items = self.client_for(None).get(seasons_url(self.league)).json()["results"]
        item = next(i for i in items if i["pk"] == closed.pk)
        self.assertIsNone(item["current_round"])
        self.assertIsNone(item["total_regular_rounds"])

        start_season(closed)
        swiss, _ = make_closed_season(
            self.org, self.league, 4, start=now, format="swiss", swiss_rounds=2
        )
        start_season(swiss)
        items = {
            i["pk"]: i
            for i in self.client_for(None)
            .get(seasons_url(self.league))
            .json()["results"]
        }
        self.assertEqual(items[closed.pk]["total_regular_rounds"], 3)
        self.assertEqual(items[closed.pk]["current_round"], 1)
        self.assertEqual(items[swiss.pk]["total_regular_rounds"], 2)
        self.assertEqual(items[swiss.pk]["current_round"], 1)
        detail = self.client_for(None).get(season_url(closed)).json()
        self.assertEqual(detail["current_round"], 1)


class GenerateTest(ScheduleApiBase):
    def swiss(self, teams: int = 4, rounds: int = 3) -> Season:
        season, _ = self.started(teams, format="swiss", swiss_rounds=rounds)
        return season

    def test_generate_next_swiss_round_requires_previous_complete(self) -> None:
        season = self.swiss()
        admin = self.client_for(self.admin)
        self.assert_code(
            admin.post(generate_url(season), {}, format="json"), 400, "round_incomplete"
        )
        complete_round(season, 1)
        response = admin.post(generate_url(season), {"round": 2}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual([m["round"] for m in response.json()], [2, 2])
        self.assert_code(
            admin.post(generate_url(season), {"round": 2}, format="json"),
            400,
            "already_generated",
        )
        self.assert_code(
            admin.post(generate_url(season), {}, format="json"), 400, "round_incomplete"
        )
        self.assertEqual(
            self.client_for(self.staff)
            .post(generate_url(season), {}, format="json")
            .status_code,
            403,
        )

    def test_generate_round_robin_already_generated(self) -> None:
        season, _ = self.started(4)
        self.assert_code(
            self.client_for(self.admin).post(generate_url(season), {}, format="json"),
            400,
            "already_generated",
        )

    def test_generate_outside_regular_season_refused(self) -> None:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=3
        )
        self.assert_code(
            self.client_for(self.admin).post(generate_url(season), {}, format="json"),
            400,
            "not_regular_season",
        )

    def test_generate_after_last_round_refused(self) -> None:
        season = self.swiss(rounds=1)
        complete_round(season, 1)
        self.assert_code(
            self.client_for(self.admin).post(generate_url(season), {}, format="json"),
            400,
            "schedule_complete",
        )
        self.assertFalse(SeasonMatch.objects.filter(season=season, round=2).exists())

    def test_late_swiss_round_slot_not_in_past(self) -> None:
        season = self.swiss()
        complete_round(season, 1)
        now = datetime(2026, 6, 10, 12, tzinfo=UTC)
        created = generate_next_swiss_round(season, self.admin, now=now)
        expected = next_weekly_slot_after(now, 0, season.match_time, "UTC")
        self.assertGreater(expected, now)
        self.assertGreater(expected, round_slot(2))
        for match in created:
            self.assertEqual(match.default_slot_at, expected)
            self.assertEqual(match.scheduled_at, expected)

        on_time = self.swiss()
        complete_round(on_time, 1)
        created = generate_next_swiss_round(
            on_time, self.admin, now=round_slot(1) + timedelta(days=1)
        )
        self.assertEqual({m.default_slot_at for m in created}, {round_slot(2)})

    def test_two_division_generation_positions_start_at_one(self) -> None:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=3
        )
        side = Division.objects.create(season=season, name="Side", order=1)
        for _ in range(4):
            make_team(season, make_org_member(self.org), division=side)
        start_season(season)
        season.refresh_from_db()
        complete_round(season, 1)
        generate_next_swiss_round(season, self.admin, now=during(1))
        for division in season.divisions.all():
            for round_n in (1, 2):
                positions = sorted(
                    SeasonMatch.objects.filter(
                        division=division, round=round_n
                    ).values_list("position", flat=True)
                )
                self.assertEqual(positions, [1, 2], (division.name, round_n))

    def test_single_active_team_division_gets_bye(self) -> None:
        season, teams = self.started(3, format="swiss", swiss_rounds=3)
        complete_round(season, 1)
        for team in teams[1:]:
            withdraw_team(team, None)
        for round_n in (2, 3):
            created = generate_next_swiss_round(season, self.admin, now=during(1))
            self.assertEqual(len(created), 1)
            self.assertEqual(
                (created[0].round, created[0].team_a_id, created[0].team_b_id),
                (round_n, teams[0].pk, None),
            )
            self.assertEqual(created[0].status, "completed")

    def test_played_pairs_excludes_cancelled_includes_double_forfeit(self) -> None:
        season, teams = make_closed_season(self.org, self.league, 7)
        a, b, c, d, e, f, g = teams
        make_match(season, a, b, position=1, status="completed")
        make_match(season, c, d, position=2, status="cancelled")
        make_match(season, e, f, position=3, status="forfeit", double_forfeit=True)
        make_match(season, g, None, position=4, status="completed")
        make_match(season, a, c, round=2, position=1, status="scheduled")
        self.assertEqual(
            served_played_pairs(season.divisions.get(is_default=True)),
            {frozenset((a.pk, b.pk)), frozenset((e.pk, f.pk))},
        )


class WithdrawalTest(ScheduleApiBase):
    def test_mid_season_withdrawal_forfeits_scheduled_leaves_reported(self) -> None:
        season, teams = self.started(4, match_best_of=3)
        quitter = teams[0]
        first = SeasonMatch.objects.get(
            Q(team_a=quitter) | Q(team_b=quitter), season=season, round=1
        )
        games = [{"winner_team_id": quitter.pk, "steam_match_id": None}] * 2
        SeasonMatch.objects.filter(pk=first.pk).update(
            status="reported", reported_games=games, reported_by_team=quitter
        )
        response = self.client_for(self.admin).post(withdraw_url(quitter))
        self.assertEqual(response.status_code, 200, response.content)
        first.refresh_from_db()
        self.assertEqual(first.status, "reported")
        self.assertEqual(first.reported_games, games)
        rest = SeasonMatch.objects.filter(
            Q(team_a=quitter) | Q(team_b=quitter), season=season, round__gt=1
        )
        self.assertEqual(rest.count(), 2)
        for match in rest:
            self.assertEqual(match.status, "forfeit")
            self.assertEqual(match.forfeit_by_id, quitter.pk)
            opponent = (
                match.team_b_id if match.team_a_id == quitter.pk else match.team_a_id
            )
            self.assertEqual(match.winner_id, opponent)
            wins = (match.team_a_wins, match.team_b_wins)
            expected = (0, 2) if match.team_a_id == quitter.pk else (2, 0)
            self.assertEqual(wins, expected)
        untouched = SeasonMatch.objects.filter(season=season).exclude(
            Q(team_a=quitter) | Q(team_b=quitter)
        )
        self.assertFalse(untouched.exclude(status="scheduled").exists())

    def test_withdrawal_supersedes_pending(self) -> None:
        season, teams = self.started(4)
        quitter = teams[1]
        match = SeasonMatch.objects.filter(
            Q(team_a=quitter) | Q(team_b=quitter), season=season
        ).first()
        assert match is not None
        proposal = RescheduleProposal.objects.create(
            match=match, proposed_by_team=quitter, proposed_at=during(5)
        )
        withdraw_team(quitter, self.admin)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "superseded")

    def test_supersede_pending_only_touches_pending(self) -> None:
        season, teams = self.started(4)
        match = SeasonMatch.objects.filter(season=season).first()
        assert match is not None and match.team_a is not None
        declined = RescheduleProposal.objects.create(
            match=match,
            proposed_by_team=match.team_a,
            proposed_at=during(3),
            status="declined",
        )
        pending = RescheduleProposal.objects.create(
            match=match, proposed_by_team=match.team_a, proposed_at=during(4)
        )
        other = SeasonMatch.objects.exclude(pk=match.pk).filter(season=season).first()
        assert other is not None and other.team_a is not None
        elsewhere = RescheduleProposal.objects.create(
            match=other, proposed_by_team=other.team_a, proposed_at=during(4)
        )
        supersede_pending(match)
        for proposal, status in (
            (declined, "declined"),
            (pending, "superseded"),
            (elsewhere, "pending"),
        ):
            proposal.refresh_from_db()
            self.assertEqual(proposal.status, status)


class MatchReadTest(ScheduleApiBase):
    def setUp(self) -> None:
        super().setUp()
        self.season, self.teams = self.started(4)
        self.match = SeasonMatch.objects.filter(season=self.season, round=1).first()
        assert self.match is not None
        self.proposal = RescheduleProposal.objects.create(
            match=self.match,
            proposed_by_team=self.match.team_a,
            proposed_at=during(2),
        )

    def captain_of(self, team_id: int | None) -> CustomUser:
        team = SeasonTeam.objects.get(pk=team_id)
        assert team.captain is not None
        return team.captain

    def third_captain(self) -> CustomUser:
        third = next(
            t
            for t in self.teams
            if t.pk not in (self.match.team_a_id, self.match.team_b_id)
        )
        assert third.captain is not None
        return third.captain

    def test_match_list_filters(self) -> None:
        client = self.client_for(None)
        everything = client.get(matches_url(self.season)).json()
        self.assertEqual(len(everything), 6)
        self.assertEqual(
            len(client.get(matches_url(self.season, "?round=2")).json()), 2
        )
        self.assertEqual(
            len(client.get(matches_url(self.season, "?stage=regular")).json()), 6
        )
        self.assertEqual(
            client.get(matches_url(self.season, "?stage=playoff")).json(), []
        )
        team = self.teams[0]
        mine = client.get(matches_url(self.season, f"?team={team.pk}")).json()
        self.assertEqual(len(mine), 3)
        for row in mine:
            self.assertIn(team.pk, (row["team_a"]["pk"], row["team_b"]["pk"]))
        division = self.season.divisions.get(is_default=True)
        self.assertEqual(
            len(
                client.get(matches_url(self.season, f"?division={division.pk}")).json()
            ),
            6,
        )
        for bad in ("?round=x", "?stage=final", "?team=0", "?division=-1"):
            with self.subTest(query=bad):
                self.assert_code(
                    client.get(matches_url(self.season, bad)), 400, "invalid_request"
                )

    def test_match_detail_pending_reschedule_redacted(self) -> None:
        url = match_url(self.match)
        for user in (
            self.captain_of(self.match.team_a_id),
            self.captain_of(self.match.team_b_id),
            self.staff,
            self.admin,
        ):
            with self.subTest(user=user.pk):
                data = self.client_for(user).get(url).json()
                self.assertEqual(data["pending_reschedule"]["pk"], self.proposal.pk)
                self.assertEqual(
                    data["pending_reschedule"]["proposed_by_team_id"],
                    self.match.team_a_id,
                )
        for user in (None, self.third_captain()):
            with self.subTest(user=user):
                data = self.client_for(user).get(url).json()
                self.assertIsNone(data["pending_reschedule"])
        other = SeasonMatch.objects.exclude(pk=self.match.pk).first()
        assert other is not None
        _, other_league = make_org_league()
        foreign, _ = make_closed_season(self.org, other_league, 2)
        response = self.client_for(None).get(
            f"/api/seasons/{foreign.pk}/matches/{other.pk}/"
        )
        self.assertEqual(response.status_code, 404)

    def test_match_list_pending_reschedule_redacted(self) -> None:
        def proposal_for(user: CustomUser | None) -> Any:
            rows = self.client_for(user).get(matches_url(self.season)).json()
            return next(r for r in rows if r["pk"] == self.match.pk)[
                "pending_reschedule"
            ]

        self.assertIsNotNone(proposal_for(self.captain_of(self.match.team_b_id)))
        self.assertIsNotNone(proposal_for(self.staff))
        self.assertIsNone(proposal_for(None))
        self.assertIsNone(proposal_for(self.third_captain()))

    def test_draft_season_matches_404(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="draft")
        for user in (None, self.staff, self.captain_of(self.match.team_a_id)):
            with self.subTest(user=user):
                client = self.client_for(user)
                self.assertEqual(client.get(matches_url(self.season)).status_code, 404)
                self.assertEqual(client.get(match_url(self.match)).status_code, 404)
        self.assertEqual(
            self.client_for(self.admin).get(match_url(self.match)).status_code, 200
        )

    def test_reads_survive_disable(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        client = self.client_for(None)
        for url in (
            season_url(self.season),
            teams_url(self.season),
            team_url(self.teams[0]),
            matches_url(self.season),
            match_url(self.match),
        ):
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 200)
        self.assertEqual(
            self.client_for(self.admin)
            .post(generate_url(self.season), {}, format="json")
            .status_code,
            404,
        )
