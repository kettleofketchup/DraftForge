import ast
from pathlib import Path

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from seasons import types
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import (
    LeftReason,
    MatchStage,
    MatchStatus,
    MemberRole,
    NextSlot,
    PointsModel,
    ProposalStatus,
    ReportResponse,
    SeasonFormat,
    SeasonStatus,
    TeamStatus,
    Tiebreaker,
)
from seasons.selectors import roster_at_withdrawal
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import (
    make_match,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)


class SeasonModelTests(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.season = make_season(self.league)
        self.captain = make_org_member(self.org)
        self.other = make_org_member(self.org)

    def test_manage_py_check_passes(self) -> None:
        call_command("check")

    def test_settings_row_defaults_to_disabled(self) -> None:
        _, league = make_org_league(enabled=False)
        self.assertFalse(LeagueSeasonSettings.objects.get(league=league).enabled)

    def test_one_active_team_per_user_per_season(self) -> None:
        make_team(self.season, self.captain)
        other_team = make_team(self.season, self.other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SeasonTeamMember.objects.create(
                team=other_team, user=self.captain, role="player"
            )
        SeasonTeamMember.objects.create(
            team=other_team,
            user=self.captain,
            role="player",
            active=False,
            left_reason="removed",
            left_at=timezone.now(),
        )

    def test_inactive_requires_left_reason(self) -> None:
        team = make_team(self.season, self.captain)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SeasonTeamMember.objects.create(
                team=team, user=self.other, role="player", active=False
            )

    def test_active_requires_user(self) -> None:
        team = make_team(self.season, self.captain)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SeasonTeamMember.objects.create(team=team, user=None, role="player")
        SeasonTeamMember.objects.create(
            team=team, user=None, role="player", active=False, left_reason="forgotten"
        )

    def test_one_default_division_per_season(self) -> None:
        Division.objects.create(season=self.season, name="Second", order=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Division.objects.create(
                season=self.season, name="Third", order=2, is_default=True
            )

    def test_division_name_unique_per_season(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            Division.objects.create(season=self.season, name="Main", order=1)
        other = make_season(self.league)
        self.assertTrue(other.divisions.filter(name="Main").exists())

    def test_match_unique_per_division_stage_round_position(self) -> None:
        main = self.season.divisions.get(is_default=True)
        second = Division.objects.create(season=self.season, name="Second", order=1)
        a = make_team(self.season, self.captain)
        b = make_team(self.season, self.other)
        c = make_team(self.season, make_org_member(self.org), division=second)
        d = make_team(self.season, make_org_member(self.org), division=second)
        make_match(self.season, a, b, division=main)
        make_match(self.season, c, d, division=second)
        make_match(self.season, a, b, division=main, stage="playoff")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_match(self.season, b, a, division=main)

    def test_team_a_required_for_regular_stage(self) -> None:
        b = make_team(self.season, self.other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_match(self.season, None, b, division=b.division)
        make_match(self.season, None, b, division=b.division, stage="playoff")

    def test_team_a_differs_from_team_b(self) -> None:
        a = make_team(self.season, self.captain)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_match(self.season, a, a)
        make_match(self.season, a, None, status="completed")

    def test_double_forfeit_check(self) -> None:
        a = make_team(self.season, self.captain)
        b = make_team(self.season, self.other)
        make_match(self.season, a, b, double_forfeit=True, status="forfeit")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_match(self.season, a, b, position=2, double_forfeit=True, forfeit_by=a)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_match(
                self.season, a, b, position=3, stage="playoff", double_forfeit=True
            )

    def test_team_name_unique_case_insensitive_among_active(self) -> None:
        SeasonTeam.objects.create(
            season=self.season, name="Foo", captain=self.captain, status="pending"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            SeasonTeam.objects.create(
                season=self.season, name="foo", captain=self.other, status="pending"
            )
        other_season = make_season(self.league)
        SeasonTeam.objects.create(
            season=other_season, name="Bar", captain=self.captain, status="rejected"
        )
        SeasonTeam.objects.create(
            season=other_season, name="bar", captain=self.other, status="pending"
        )

    def test_member_season_denormalized_from_team(self) -> None:
        team = make_team(self.season, self.captain)
        member = SeasonTeamMember(team=team, user=self.other, role="substitute")
        member.save()
        member.refresh_from_db()
        self.assertEqual(member.season_id, self.season.pk)

    def test_roster_at_withdrawal_query(self) -> None:
        third = make_org_member(self.org)
        team = make_team(self.season, self.captain, [self.other])
        SeasonTeamMember.objects.create(team=team, user=third, role="substitute")
        removed = make_org_member(self.org)
        SeasonTeamMember.objects.create(
            team=team, user=removed, active=False, left_reason="removed"
        )
        active_ids = set(
            SeasonTeamMember.objects.filter(team=team, active=True).values_list(
                "pk", flat=True
            )
        )

        withdraw_team(team, None)

        team.refresh_from_db()
        self.assertEqual(team.status, TeamStatus.WITHDRAWN)
        roster = list(roster_at_withdrawal(team))
        self.assertEqual({m.pk for m in roster}, active_ids)
        for member in roster:
            self.assertFalse(member.active)
            self.assertEqual(member.left_at, team.withdrawn_at)

    def test_one_pending_proposal_per_match(self) -> None:
        a = make_team(self.season, self.captain)
        b = make_team(self.season, self.other)
        match = make_match(self.season, a, b)
        when = timezone.now()
        RescheduleProposal.objects.create(
            match=match, proposed_by_team=a, proposed_at=when, status="declined"
        )
        RescheduleProposal.objects.create(
            match=match, proposed_by_team=a, proposed_at=when
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            RescheduleProposal.objects.create(
                match=match, proposed_by_team=b, proposed_at=when
            )

    def test_unique_league_number(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            Season.objects.create(league=self.league, number=self.season.number)
        _, other_league = make_org_league()
        Season.objects.create(league=other_league, number=self.season.number)

    def test_season_defaults(self) -> None:
        self.assertEqual(self.season.status, SeasonStatus.DRAFT)
        self.assertEqual((self.season.roster_min, self.season.roster_max), (5, 7))
        self.assertEqual(self.season.match_best_of, 2)
        self.assertEqual(self.season.points_model, PointsModel.GAME_POINTS)
        self.assertEqual(self.season.playoff_best_of, 3)
        self.assertEqual(self.season.reschedule_window_days, 3)
        self.assertEqual(
            self.season.tiebreakers, list(types.DEFAULT_TIEBREAKERS_ROUND_ROBIN)
        )

    def test_choices_match_types_module(self) -> None:
        pairs = [
            (SeasonStatus, types.SEASON_STATUSES),
            (SeasonFormat, types.SEASON_FORMATS),
            (PointsModel, types.POINTS_MODELS),
            (Tiebreaker, types.TIEBREAKERS),
            (TeamStatus, types.TEAM_STATUSES),
            (MemberRole, types.MEMBER_ROLES),
            (LeftReason, types.LEFT_REASONS),
            (MatchStage, types.MATCH_STAGES),
            (MatchStatus, types.MATCH_STATUSES),
            (ReportResponse, types.REPORT_RESPONSES),
            (ProposalStatus, types.PROPOSAL_STATUSES),
            (NextSlot, types.NEXT_SLOTS),
        ]
        for enum, values in pairs:
            with self.subTest(enum=enum.__name__):
                self.assertEqual(set(enum.values), set(values))

    def test_types_module_has_no_django_import(self) -> None:
        tree = ast.parse(Path(types.__file__).read_text())
        modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
        self.assertFalse(
            [m for m in modules if m.split(".")[0] in {"django", "rest_framework"}]
        )
