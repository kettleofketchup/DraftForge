from datetime import timedelta

from django.test import TestCase
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from seasons.api_schemas import DivisionCreate, DivisionUpdate, SeasonUpdate
from seasons.engine.swiss import pair_round_one
from seasons.models import (
    Division,
    RescheduleProposal,
    Season,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.services.lifecycle import (
    create_division,
    transition,
    update_division,
    update_season,
)
from seasons.services.schedule import (
    division_current_round,
    generate_next_swiss_round,
)
from seasons.services.standings import division_standings
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import (
    SCHEDULE_START,
    complete_round,
    make_closed_season,
    make_match,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
    round_slot,
    start_season,
)
from seasons.tests.test_permissions_matrix import transition_url


def make_team_member(team: SeasonTeam, user: CustomUser) -> SeasonTeamMember:
    return SeasonTeamMember.objects.create(team=team, user=user, role="player")


class LifecycleTest(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.admin = CustomUser.objects.create_user(
            username="lifecycle_admin", password="x", is_staff=True
        )

    def assert_refused(self, season: Season, to: str, code: str) -> None:
        with self.assertRaises(ValidationError) as ctx:
            transition(season, to, self.admin)
        self.assertEqual(ctx.exception.detail["code"], code)
        season.refresh_from_db()

    def test_open_registration_validates(self) -> None:
        season = make_season(self.league)
        Season.objects.filter(pk=season.pk).update(roster_min=8, roster_max=7)
        self.assert_refused(season, "registration_open", "invalid_roster_size")
        Season.objects.filter(pk=season.pk).update(
            roster_min=5, format="swiss", swiss_rounds=None
        )
        self.assert_refused(season, "registration_open", "swiss_rounds_required")
        Season.objects.filter(pk=season.pk).update(swiss_rounds=3, timezone="Bad/Zone")
        self.assert_refused(season, "registration_open", "invalid_timezone")
        self.assertEqual(season.status, "draft")
        Season.objects.filter(pk=season.pk).update(timezone="UTC")
        self.assertEqual(
            transition(season, "registration_open", self.admin).status,
            "registration_open",
        )

    def test_close_and_reopen_registration(self) -> None:
        season = make_season(self.league, status="registration_open")
        season = transition(season, "registration_closed", self.admin)
        self.assertEqual(season.status, "registration_closed")
        season = transition(season, "registration_open", self.admin)
        self.assertEqual(season.status, "registration_open")
        season = transition(season, "registration_closed", self.admin)
        team_a = make_team(season, make_org_member(self.org))
        team_b = make_team(season, make_org_member(self.org))
        make_match(season, team_a, team_b)
        self.assert_refused(season, "registration_open", "bad_transition")

    def test_cancel_from_registration_open(self) -> None:
        season = make_season(self.league, status="registration_open")
        self.assertEqual(
            transition(season, "cancelled", self.admin).status, "cancelled"
        )
        closed = make_season(self.league, status="registration_closed")
        self.assertEqual(
            transition(closed, "cancelled", self.admin).status, "cancelled"
        )

    def test_draft_to_cancelled_refused(self) -> None:
        season = make_season(self.league)
        response = APIClient()
        response.force_authenticate(self.admin)
        result = response.post(
            transition_url(season), {"to": "cancelled"}, format="json"
        )
        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.json()["code"], "bad_transition")
        season.refresh_from_db()
        self.assertEqual(season.status, "draft")

    def test_illegal_transition_refused(self) -> None:
        season = make_season(self.league)
        for to in ("regular_season", "registration_closed", "completed", "draft"):
            with self.subTest(to=to):
                self.assert_refused(season, to, "bad_transition")
        cancelled = make_season(self.league, status="cancelled")
        self.assert_refused(cancelled, "registration_open", "bad_transition")

    def test_transition_writes_log_and_structlog_event(self) -> None:
        season = make_season(self.league)
        with capture_logs() as logs:
            transition(season, "registration_open", self.admin)
        row = SeasonLog.objects.get(season=season, action="season_transition")
        self.assertEqual(row.actor, self.admin)
        self.assertEqual(row.details["from"], "draft")
        self.assertEqual(row.details["to"], "registration_open")
        events = [e for e in logs if e["event"] == "season_transition"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["system"], "seasons")
        self.assertEqual(events[0]["subsystem"], "lifecycle")
        self.assertEqual(events[0]["season_id"], season.pk)

    def test_create_division_stores_both_caps(self) -> None:
        season = make_season(self.league, status="registration_open")
        division = create_division(
            season,
            self.admin,
            DivisionCreate(name="Upper", team_mmr_total_cap=24000, player_mmr_cap=6000),
        )
        division.refresh_from_db()
        self.assertEqual(division.team_mmr_total_cap, 24000)
        self.assertEqual(division.player_mmr_cap, 6000)

    def _assert_division_cap_frozen(self, field: str) -> None:
        season = make_season(self.league, status="registration_open")
        division = Division.objects.create(season=season, name="Upper", order=1)
        update_division(division, self.admin, DivisionUpdate(**{field: 5000}))
        Season.objects.filter(pk=season.pk).update(status="registration_closed")
        division = Division.objects.select_related("season").get(pk=division.pk)
        with self.assertRaises(ValidationError) as ctx:
            update_division(division, self.admin, DivisionUpdate(**{field: 4000}))
        self.assertEqual(ctx.exception.detail["code"], "season_frozen")
        division.refresh_from_db()
        self.assertEqual(getattr(division, field), 5000)
        update_division(division, self.admin, DivisionUpdate(name="Premier"))

    def test_division_total_cap_frozen_after_registration_closed(self) -> None:
        self._assert_division_cap_frozen("team_mmr_total_cap")

    def test_division_player_cap_frozen_after_registration_closed(self) -> None:
        self._assert_division_cap_frozen("player_mmr_cap")


class SeasonStartTest(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()

    def assert_start_refused(self, season: Season, code: str) -> None:
        with self.assertRaises(ValidationError) as ctx:
            start_season(season)
        self.assertEqual(ctx.exception.detail["code"], code)
        season.refresh_from_db()
        self.assertEqual(season.status, "registration_closed")
        self.assertFalse(SeasonMatch.objects.filter(season=season).exists())

    def test_start_requires_season_starts_at(self) -> None:
        season, _ = make_closed_season(self.org, self.league, 4, start=None)
        self.assert_start_refused(season, "start_date_required")

    def test_start_requires_two_approved_per_division_no_pending_roster_sizes(
        self,
    ) -> None:
        season, teams = make_closed_season(self.org, self.league, 1)
        self.assert_start_refused(season, "not_enough_teams")
        teams.append(make_team(season, make_org_member(self.org)))
        side = Division.objects.create(season=season, name="Side", order=1)
        lone = make_team(season, make_org_member(self.org), division=side)
        self.assert_start_refused(season, "not_enough_teams")
        withdraw_team(lone, None)
        pending = make_team(season, make_org_member(self.org), status="pending")
        self.assert_start_refused(season, "teams_pending")
        SeasonTeam.objects.filter(pk=pending.pk).update(status="rejected")
        Season.objects.filter(pk=season.pk).update(roster_min=2)
        self.assert_start_refused(season, "roster_size")
        Season.objects.filter(pk=season.pk).update(roster_min=1, roster_max=1)
        make_team_member(teams[0], make_org_member(self.org))
        self.assert_start_refused(season, "roster_size")
        Season.objects.filter(pk=season.pk).update(roster_max=7)
        self.assertEqual(start_season(season).status, "regular_season")

    def test_start_swiss_limits(self) -> None:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=4
        )
        self.assert_start_refused(season, "swiss_rounds_too_many")
        Season.objects.filter(pk=season.pk).update(swiss_rounds=3)
        big, _ = make_closed_season(
            self.org, self.league, 33, format="swiss", swiss_rounds=3
        )
        self.assert_start_refused(big, "swiss_rounds_too_many")
        odd, _ = make_closed_season(
            self.org, self.league, 5, format="swiss", swiss_rounds=5
        )
        self.assertEqual(start_season(odd).status, "regular_season")
        self.assertEqual(start_season(season).status, "regular_season")

    def test_start_two_divisions_with_playoffs_refused(self) -> None:
        season, _ = make_closed_season(self.org, self.league, 2, playoff_size=2)
        side = Division.objects.create(season=season, name="Side", order=1)
        make_team(season, make_org_member(self.org), division=side)
        make_team(season, make_org_member(self.org), division=side)
        self.assert_start_refused(season, "playoffs_unbuildable")
        small, _ = make_closed_season(self.org, self.league, 3, playoff_size=4)
        self.assert_start_refused(small, "playoffs_unbuildable")

    def test_withdrawn_team_in_second_division_does_not_block_start(self) -> None:
        season, _ = make_closed_season(self.org, self.league, 4, playoff_size=4)
        side = Division.objects.create(season=season, name="B", order=1)
        gone = make_team(season, make_org_member(self.org), division=side)
        withdraw_team(gone, None)
        self.assertEqual(start_season(season).status, "regular_season")
        self.assertFalse(SeasonMatch.objects.filter(division=side).exists())

    def test_start_generates_rr_schedule_with_default_slots(self) -> None:
        season, teams = make_closed_season(self.org, self.league, 5)
        with capture_logs() as logs:
            start_season(season)
        matches = list(SeasonMatch.objects.filter(season=season))
        self.assertEqual(len(matches), 15)
        for match in matches:
            self.assertEqual(match.default_slot_at, round_slot(match.round))
            self.assertEqual(match.scheduled_at, match.default_slot_at)
            self.assertEqual(match.best_of, season.match_best_of)
            self.assertEqual(match.stage, "regular")
            expected = "completed" if match.team_b_id is None else "scheduled"
            self.assertEqual(match.status, expected)
        for round_n in range(1, 6):
            positions = sorted(m.position for m in matches if m.round == round_n)
            self.assertEqual(positions, [1, 2, 3])
        byes = [m for m in matches if m.team_b_id is None]
        self.assertEqual(sorted(m.team_a_id for m in byes), sorted(t.pk for t in teams))
        self.assertTrue(
            SeasonLog.objects.filter(
                season=season, action="schedule_generated"
            ).exists()
        )
        events = [e for e in logs if e["event"] == "season_schedule_generated"]
        self.assertEqual(events[0]["subsystem"], "schedule")

        double, _ = make_closed_season(
            self.org, self.league, 4, format="double_round_robin"
        )
        start_season(double)
        self.assertEqual(
            SeasonMatch.objects.filter(season=double)
            .values("round")
            .distinct()
            .count(),
            6,
        )

    def test_start_generates_swiss_round_one(self) -> None:
        season, teams = make_closed_season(
            self.org, self.league, 5, format="swiss", swiss_rounds=3
        )
        start_season(season)
        matches = list(SeasonMatch.objects.filter(season=season).order_by("position"))
        self.assertEqual([m.round for m in matches], [1, 1, 1])
        self.assertEqual([m.position for m in matches], [1, 2, 3])
        self.assertIsNone(matches[-1].team_b_id)
        self.assertEqual(matches[-1].status, "completed")
        self.assertEqual(matches[0].default_slot_at, round_slot(1))
        expected = pair_round_one([(t.pk, None) for t in teams], season.pk)
        self.assertEqual(
            [(m.team_a_id, m.team_b_id) for m in matches],
            [(p.a, p.b) for p in expected],
        )

    def test_lower_playoff_size_allowed_in_regular_season(self) -> None:
        season = make_season(self.league, playoff_size=8)
        Season.objects.filter(pk=season.pk).update(status="regular_season")
        update_season(season, None, SeasonUpdate(playoff_size=4))
        with self.assertRaises(ValidationError) as ctx:
            update_season(season, None, SeasonUpdate(playoff_size=8))
        self.assertEqual(ctx.exception.detail["code"], "season_frozen")
        update_season(season, None, SeasonUpdate(playoff_size=0))
        season.refresh_from_db()
        self.assertEqual(season.playoff_size, 0)
        with self.assertRaises(ValidationError):
            update_season(season, None, SeasonUpdate(roster_max=9))

    def test_current_round_is_last_round_after_regular_season(self) -> None:
        season, _ = make_closed_season(self.org, self.league, 4)
        start_season(season)
        division = season.divisions.get(is_default=True)
        before = SCHEDULE_START - timedelta(days=1)
        season.refresh_from_db()
        self.assertEqual(division_current_round(season, division, before), 1)
        for status in ("playoffs", "completed", "cancelled"):
            with self.subTest(status=status):
                season.status = status
                self.assertEqual(division_current_round(season, division, before), 3)

    def test_cancel_from_regular_cancels_open_matches_and_unopened_byes_and_forfeits(
        self,
    ) -> None:
        season, teams = make_closed_season(self.org, self.league, 7)
        start_season(season)
        complete_round(season, 1)
        complete_round(season, 2)
        quitter = teams[3]
        withdraw_team(quitter, None, now=round_slot(2) + timedelta(hours=1))
        open_match = SeasonMatch.objects.filter(
            season=season, round=3, status="scheduled"
        ).first()
        assert open_match is not None
        proposal = RescheduleProposal.objects.create(
            match=open_match,
            proposed_by_team=open_match.team_a,
            proposed_at=round_slot(3) + timedelta(days=1),
        )
        transition(season, "cancelled", None, now=round_slot(3) + timedelta(hours=1))
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "superseded")
        late = SeasonMatch.objects.filter(season=season, round__gt=3)
        self.assertFalse(late.exclude(status="cancelled").exists())
        self.assertFalse(
            SeasonMatch.objects.filter(
                season=season, status__in=["scheduled", "reported"]
            ).exists()
        )
        week3_forfeit = SeasonMatch.objects.filter(
            season=season, round=3, forfeit_by=quitter
        )
        if week3_forfeit.exists():
            self.assertEqual(week3_forfeit.get().status, "forfeit")
        season.refresh_from_db()
        division = season.divisions.get(is_default=True)
        rows = division_standings(season, division, round_slot(3))
        counted_byes = SeasonMatch.objects.filter(
            season=season, team_b__isnull=True, status="completed"
        ).count()
        self.assertEqual(sum(r.byes for r in rows), counted_byes)
        self.assertLessEqual(counted_byes, 3)
        forfeits = SeasonMatch.objects.filter(season=season, status="forfeit").count()
        self.assertEqual(
            sum(r.played for r in rows),
            2 * 2 * 3 + 2 * forfeits + counted_byes,
        )

    def test_empty_swiss_division_skipped(self) -> None:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=3
        )
        side = Division.objects.create(season=season, name="Side", order=1)
        gone = [
            make_team(season, make_org_member(self.org), division=side)
            for _ in range(4)
        ]
        start_season(season)
        complete_round(season, 1)
        for team in gone:
            withdraw_team(team, None)
        created = generate_next_swiss_round(season, None, now=round_slot(2))
        self.assertEqual(
            {m.division_id for m in created}, {season.divisions.get(is_default=True).pk}
        )
        self.assertEqual(len(created), 2)
