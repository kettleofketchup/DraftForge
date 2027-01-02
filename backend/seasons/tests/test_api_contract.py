from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from pydantic import TypeAdapter, ValidationError

from seasons.api_schemas import (
    DivisionOut,
    EligibleUsersOut,
    ProposalOut,
    SeasonDetail,
    SeasonListOut,
    SeasonMatchOut,
    SeasonSettingsOut,
    SeasonTeamOut,
    SeasonTemplateListOut,
    SeasonTemplateOut,
    StandingsOut,
)
from seasons.models import Division, RescheduleProposal, SeasonGame, SeasonMatch
from seasons.serializers.users import UserSlimSerializer
from seasons.services.lifecycle import transition
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_season,
    make_team,
    start_season,
)
from seasons.tests.test_permissions_matrix import (
    MatrixCase,
    attach_role_teams,
    confirm_url,
    divisions_url,
    eligible_url,
    match_url,
    proposal_respond_url,
    proposal_withdraw_url,
    propose_url,
    report_url,
    respond_url,
    save_as_url,
    season_url,
    seasons_url,
    settings_url,
    team_url,
    teams_url,
    template_url,
    templates_url,
)

CONTRACT_ROLES: tuple[str, ...] = ("anon", "member", "captain", "staff", "league_admin")


class SeasonApiContractTest(MatrixCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        now = timezone.now()
        cls.season = make_season(
            cls.league,
            status="registration_open",
            team_mmr_total_cap=20000,
            player_mmr_cap=6500,
            registration_opens_at=now,
            registration_closes_at=now + timedelta(days=7),
            roster_lock_at=now + timedelta(days=8),
            season_starts_at=now + timedelta(days=10),
        )
        Division.objects.create(
            season=cls.season, name="Upper", order=1, team_mmr_total_cap=25000
        )
        make_season(cls.league)
        cls.teams = attach_role_teams(cls.roles, cls.season)

    def test_season_detail_matches_model(self) -> None:
        for role in CONTRACT_ROLES:
            with self.subTest(role=role):
                response = self.client_for(role).get(season_url(self.season))
                self.assertEqual(response.status_code, 200)
                SeasonDetail.model_validate(response.json())

    def test_season_list_matches_model(self) -> None:
        for role in CONTRACT_ROLES:
            with self.subTest(role=role):
                response = self.client_for(role).get(seasons_url(self.league))
                SeasonListOut.model_validate(response.json())

    def test_division_list_and_settings_match_models(self) -> None:
        response = self.client_for("anon").get(divisions_url(self.season))
        TypeAdapter(list[DivisionOut]).validate_python(response.json())
        response = self.client_for("league_admin").get(settings_url(self.league))
        SeasonSettingsOut.model_validate(response.json())

    def test_template_responses_match_models(self) -> None:
        client = self.client_for("league_admin")
        created = client.post(
            templates_url(self.league), {"name": "Contract"}, format="json"
        )
        template = SeasonTemplateOut.model_validate(created.json())
        replaced = client.put(
            template_url(self.league, template.pk), {"name": "New"}, format="json"
        )
        SeasonTemplateOut.model_validate(replaced.json())
        saved = client.post(
            save_as_url(self.season),
            {"name": "Saved", "notifications_enabled": True},
            format="json",
        )
        SeasonTemplateOut.model_validate(saved.json())
        listed = SeasonTemplateListOut.model_validate(
            client.get(templates_url(self.league)).json()
        )
        self.assertEqual([t.name for t in listed.results], ["New", "Saved"])

    def test_extra_or_missing_field_fails(self) -> None:
        data = self.client_for("anon").get(season_url(self.season)).json()
        with self.assertRaises(ValidationError):
            SeasonDetail.model_validate({**data, "surprise": 1})
        data.pop("team_count")
        with self.assertRaises(ValidationError):
            SeasonDetail.model_validate(data)

    def test_user_slim_fields(self) -> None:
        data = UserSlimSerializer(self.roles["member"]).data
        self.assertEqual(
            set(data),
            {
                "pk",
                "username",
                "nickname",
                "avatar",
                "avatarUrl",
                "discordId",
                "discordNickname",
            },
        )
        self.assertEqual(data["pk"], self.roles["member"].pk)

    def test_team_list_and_detail_match_model(self) -> None:
        for role in CONTRACT_ROLES:
            with self.subTest(role=role):
                client = self.client_for(role)
                listed = client.get(teams_url(self.season))
                self.assertEqual(listed.status_code, 200)
                self.assertTrue(listed.json())
                TypeAdapter(list[SeasonTeamOut]).validate_python(listed.json())
                detail = client.get(team_url(self.teams["captain"]))
                SeasonTeamOut.model_validate(detail.json())

    def test_eligible_users_matches_model(self) -> None:
        for role in ("member", "league_admin"):
            with self.subTest(role=role):
                response = self.client_for(role).get(
                    eligible_url(self.season, "season")
                )
                self.assertEqual(response.status_code, 200)
                EligibleUsersOut.model_validate(response.json())

    def test_captain_viewer_block(self) -> None:
        data = self.client_for("captain").get(season_url(self.season)).json()
        SeasonDetail.model_validate(data)
        self.assertEqual(data["viewer"]["team_id"], self.teams["captain"].pk)
        self.assertTrue(data["viewer"]["is_captain"])
        self.assertFalse(data["viewer"]["can_register"])


class MatchApiContractTest(MatrixCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, _ = make_closed_season(cls.org, cls.league, 3)
        cls.teams = attach_role_teams(cls.roles, cls.season)
        start_season(cls.season)
        captain_team = cls.teams["captain"]
        cls.match = SeasonMatch.objects.filter(
            Q(team_a=captain_team) | Q(team_b=captain_team),
            season=cls.season,
            team_b__isnull=False,
        ).first()
        RescheduleProposal.objects.create(
            match=cls.match,
            proposed_by_team=captain_team,
            proposed_at=timezone.now() + timedelta(days=2),
        )
        reported = (
            SeasonMatch.objects.filter(season=cls.season, team_b__isnull=False)
            .exclude(pk=cls.match.pk)
            .first()
        )
        SeasonMatch.objects.filter(pk=reported.pk).update(
            status="reported",
            reported_games=[{"winner_team_id": reported.team_a_id}],
            reported_by_team=reported.team_a,
        )
        done = (
            SeasonMatch.objects.filter(
                season=cls.season, status="scheduled", team_b__isnull=False
            )
            .exclude(pk=cls.match.pk)
            .first()
        )
        SeasonMatch.objects.filter(pk=done.pk).update(
            status="completed", winner=done.team_a, team_a_wins=2
        )
        for number in (1, 2):
            SeasonGame.objects.create(match=done, number=number, winner=done.team_a)

    def test_match_list_and_detail_match_model(self) -> None:
        for role in CONTRACT_ROLES:
            with self.subTest(role=role):
                client = self.client_for(role)
                listed = client.get(f"/api/seasons/{self.season.pk}/matches/")
                self.assertEqual(listed.status_code, 200)
                rows = TypeAdapter(list[SeasonMatchOut]).validate_python(listed.json())
                self.assertTrue(any(r.games for r in rows))
                self.assertTrue(any(r.reported_games for r in rows))
                self.assertTrue(any(r.team_b is None for r in rows))
                detail = client.get(match_url(self.match)).json()
                parsed = SeasonMatchOut.model_validate(detail)
                shown = parsed.pending_reschedule is not None
                self.assertEqual(shown, role in {"captain", "staff", "league_admin"})

    def test_detail_and_list_have_current_round(self) -> None:
        for role in CONTRACT_ROLES:
            with self.subTest(role=role):
                client = self.client_for(role)
                detail = SeasonDetail.model_validate(
                    client.get(season_url(self.season)).json()
                )
                self.assertIsNotNone(detail.current_round)
                listed = SeasonListOut.model_validate(
                    client.get(seasons_url(self.league)).json()
                )
                item = next(i for i in listed.results if i.pk == self.season.pk)
                self.assertIsNotNone(item.current_round)
                self.assertIsNotNone(item.total_regular_rounds)


class ReportedMatchContractTest(MatrixCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, _ = make_closed_season(cls.org, cls.league, 0)
        cls.teams = attach_role_teams(cls.roles, cls.season)
        cls.opponent = make_team(cls.season, cls.roles["member"])
        start_season(cls.season)
        cls.match = SeasonMatch.objects.get(
            Q(team_a=cls.teams["captain"], team_b=cls.opponent)
            | Q(team_a=cls.opponent, team_b=cls.teams["captain"]),
            season=cls.season,
        )

    def test_reported_match_matches_model(self) -> None:
        captain = self.teams["captain"]
        reported = self.client_for("captain").post(
            report_url(self.match),
            {"games": [{"winner_team_id": captain.pk, "steam_match_id": 99}] * 2},
            format="json",
        )
        self.assertEqual(reported.status_code, 200, reported.content)
        parsed = SeasonMatchOut.model_validate(reported.json())
        self.assertFalse(parsed.viewer.can_respond)
        responded = self.client_for("member").post(
            respond_url(self.match), {"agree": False, "reason": "lag"}, format="json"
        )
        self.assertEqual(responded.status_code, 200, responded.content)
        SeasonMatchOut.model_validate(responded.json())
        for role, sees in (
            ("captain", True),
            ("member", True),
            ("staff", True),
            ("anon", False),
        ):
            with self.subTest(role=role):
                data = self.client_for(role).get(match_url(self.match)).json()
                parsed = SeasonMatchOut.model_validate(data)
                self.assertEqual(parsed.report_response == "disputed", sees)
                self.assertEqual(parsed.reported_by_team_id == captain.pk, sees)
                self.assertEqual(parsed.viewer.can_staff, role == "staff")
        confirmed = self.client_for("staff").post(
            confirm_url(self.match), {}, format="json"
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        parsed = SeasonMatchOut.model_validate(confirmed.json())
        self.assertEqual(len(parsed.games), 2)
        self.assertIsNone(parsed.reported_games)


class RescheduleContractTest(MatrixCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, _ = make_closed_season(cls.org, cls.league, 0)
        cls.teams = attach_role_teams(cls.roles, cls.season)
        cls.opponent = make_team(cls.season, cls.roles["member"])
        start_season(cls.season)
        cls.match = SeasonMatch.objects.get(
            Q(team_a=cls.teams["captain"], team_b=cls.opponent)
            | Q(team_a=cls.opponent, team_b=cls.teams["captain"]),
            season=cls.season,
        )
        cls.slot = (timezone.now() + timedelta(days=3)).replace(microsecond=0)
        SeasonMatch.objects.filter(pk=cls.match.pk).update(
            default_slot_at=cls.slot, scheduled_at=cls.slot
        )

    def propose(self) -> ProposalOut:
        response = self.client_for("captain").post(
            propose_url(self.match),
            {"proposed_at": (self.slot + timedelta(days=1)).isoformat()},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return ProposalOut.model_validate(response.json())

    def test_proposal_responses_match_model(self) -> None:
        first = self.propose()
        self.assertEqual(first.status, "pending")
        self.assertIsNone(first.responded_at)
        proposal = RescheduleProposal.objects.get(pk=first.pk)
        withdrawn = self.client_for("captain").post(
            proposal_withdraw_url(proposal), {}, format="json"
        )
        self.assertEqual(withdrawn.status_code, 200, withdrawn.content)
        self.assertEqual(
            ProposalOut.model_validate(withdrawn.json()).status, "withdrawn"
        )
        second = RescheduleProposal.objects.get(pk=self.propose().pk)
        for role, flags in (
            ("captain", (False, False, True)),
            ("member", (False, True, False)),
            ("staff", (False, False, False)),
            ("anon", (False, False, False)),
        ):
            with self.subTest(role=role):
                data = self.client_for(role).get(match_url(self.match)).json()
                viewer = SeasonMatchOut.model_validate(data).viewer
                self.assertEqual(
                    (
                        viewer.can_propose_reschedule,
                        viewer.can_respond_reschedule,
                        viewer.can_withdraw_reschedule,
                    ),
                    flags,
                )
        accepted = self.client_for("member").post(
            proposal_respond_url(second), {"accept": True}, format="json"
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        parsed = ProposalOut.model_validate(accepted.json())
        self.assertEqual(parsed.status, "accepted")
        self.assertIsNotNone(parsed.responded_at)


class StandingsContractTest(MatrixCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.season, _ = make_closed_season(cls.org, cls.league, 3, playoff_size=2)
        cls.teams = attach_role_teams(cls.roles, cls.season)
        start_season(cls.season)
        for round_n in sorted(
            set(
                SeasonMatch.objects.filter(season=cls.season).values_list(
                    "round", flat=True
                )
            )
        ):
            complete_round(cls.season, round_n)
        transition(cls.season, "playoffs", None)
        final = SeasonMatch.objects.get(season=cls.season, stage="playoff")
        SeasonMatch.objects.filter(pk=final.pk).update(
            status="forfeit",
            forfeit_by=final.team_b,
            winner=final.team_a,
            team_a_wins=2,
        )
        transition(cls.season, "completed", None)
        cls.champion_id = final.team_a_id

    def test_standings_match_model(self) -> None:
        for role in CONTRACT_ROLES:
            with self.subTest(role=role):
                response = self.client_for(role).get(
                    f"/api/seasons/{self.season.pk}/standings/"
                )
                self.assertEqual(response.status_code, 200)
                parsed = StandingsOut.model_validate(response.json())
                self.assertEqual(len(parsed.divisions[0].rows), 5)

    def test_list_with_champion_matches_model(self) -> None:
        for role in CONTRACT_ROLES:
            with self.subTest(role=role):
                listed = SeasonListOut.model_validate(
                    self.client_for(role).get(seasons_url(self.league)).json()
                )
                item = next(i for i in listed.results if i.pk == self.season.pk)
                assert item.champion is not None
                self.assertEqual(item.champion.pk, self.champion_id)
