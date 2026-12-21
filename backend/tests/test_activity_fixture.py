"""The Activity specs need a Discord-linked captain on the live draft's Radiant side."""

from datetime import date
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from org.models import Organization, OrgUser
from tests.data.organizations import DTX_ORG
from tests.data.tournaments import ACTIVITY_BRACKET_CONFIG
from tests.populate.activity import ACTIVITY_CAPTAIN, populate_activity_bracket_data
from tests.populate.organizations import populate_organizations_and_leagues
from tests.populate.utils import ensure_org_user
from tests.test_discord_activity import _draft_game, discord_activity_setup
from tournament.models import Game, Team, Tournament


@override_settings(CACHEOPS_ENABLED=False)
class ActivityCaptainPopulateTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        organization = Organization.objects.get(pk=DTX_ORG.pk)
        for index in range(20):
            user = CustomUser.objects.create(
                pk=500 + index,
                username=f"activity_captain_member_{index}",
                steam_account_id=500000 + index,
            )
            ensure_org_user(user, organization)
        CustomUser.objects.create(
            pk=ACTIVITY_CAPTAIN.pk,
            username=ACTIVITY_CAPTAIN.username,
            discordId=ACTIVITY_CAPTAIN.discord_id,
            steam_account_id=600000,
        )

    def test_alpha_captain_is_the_discord_linked_activity_captain(self) -> None:
        populate_activity_bracket_data(force=True)

        tournament = Tournament.objects.get(pk=ACTIVITY_BRACKET_CONFIG.pk)
        alpha = tournament.teams.get(name="Team Alpha")
        self.assertEqual(alpha.captain_id, ACTIVITY_CAPTAIN.pk)
        self.assertTrue(
            OrgUser.objects.filter(
                user_id=ACTIVITY_CAPTAIN.pk, organization_id=DTX_ORG.pk
            ).exists()
        )
        game = _draft_game(tournament)
        assert game is not None
        self.assertEqual(game.radiant_team.captain_id, ACTIVITY_CAPTAIN.pk)


@override_settings(TEST=True, RELEASE=False, CACHEOPS_ENABLED=False)
class ActivitySetupCaptainTests(TestCase):
    def test_setup_refuses_a_radiant_captain_without_discord(self) -> None:
        CustomUser.objects.create(
            pk=ACTIVITY_CAPTAIN.pk,
            username=ACTIVITY_CAPTAIN.username,
            discordId=ACTIVITY_CAPTAIN.discord_id,
        )
        captain = CustomUser.objects.create_user(username="no-discord-captain")
        rival = CustomUser.objects.create_user(username="activity-rival")
        tournament = Tournament.objects.create(
            name=ACTIVITY_BRACKET_CONFIG.name, date_played=date.today()
        )
        Game.objects.create(
            tournament=tournament,
            status="pending",
            radiant_team=Team.objects.create(
                name="R", tournament=tournament, captain=captain
            ),
            dire_team=Team.objects.create(
                name="D", tournament=tournament, captain=rival
            ),
        )

        with patch("tests.test_discord_activity.isTestEnvironment", return_value=True):
            response = discord_activity_setup(
                APIRequestFactory().post("/api/tests/discord-activity/setup/")
            )

        self.assertEqual(response.status_code, 404, response.data)
        self.assertIn("no Discord account", response.data["error"])
