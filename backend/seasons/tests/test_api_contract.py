from datetime import timedelta

from django.utils import timezone
from pydantic import TypeAdapter, ValidationError

from seasons.api_schemas import (
    DivisionOut,
    EligibleUsersOut,
    SeasonDetail,
    SeasonListOut,
    SeasonSettingsOut,
    SeasonTeamOut,
)
from seasons.models import Division
from seasons.serializers.users import UserSlimSerializer
from seasons.tests.fixtures import make_season
from seasons.tests.test_permissions_matrix import (
    MatrixCase,
    attach_role_teams,
    divisions_url,
    eligible_url,
    season_url,
    seasons_url,
    settings_url,
    team_url,
    teams_url,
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
            mmr_cap=4000,
            registration_opens_at=now,
            registration_closes_at=now + timedelta(days=7),
            roster_lock_at=now + timedelta(days=8),
            season_starts_at=now + timedelta(days=10),
        )
        Division.objects.create(season=cls.season, name="Upper", order=1, mmr_cap=5000)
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
