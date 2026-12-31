"""The TEST-stack Discord stand-in is inert outside TEST and answers inside it."""

from datetime import date
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

from django.db.models.query import QuerySet
from django.test import TestCase, override_settings
from rest_framework.test import APIClient, APIRequestFactory

from app.models import CustomUser
from discordbot.activity import fake as activity_fake
from discordbot.activity.intent import intent_key
from discordbot.activity.session import discord_json
from discordbot.models import DraftActivityChannel, DraftActivityInstance
from discordbot.tests.activity_helpers import ClearIntentsMixin
from discordbot.utils import redis_client
from draft.models import DraftTeam, HeroDraft
from tests.data.tournaments import ACTIVITY_BRACKET_CONFIG
from tests.populate.utils import flush_redis_cache
from tests.test_discord_activity import discord_activity_setup
from tournament.models import Game, Team, Tournament

DISCORD_ID = "424242424242"
INSTANCE_ID = "fake-instance-test"
OAUTH: dict[str, Any] = {"data": {"code": f"e2e-{DISCORD_ID}"}}
ME: dict[str, Any] = {"headers": {"Authorization": f"Bearer e2e-{DISCORD_ID}"}}
INSTANCE_PATH = f"/applications/123/activity-instances/{INSTANCE_ID}"


def _upstream_response() -> MagicMock:
    response = MagicMock()
    response.json.return_value = {"upstream": True}
    return response


class FakeCleanupMixin:
    def setUp(self) -> None:
        super().setUp()  # type: ignore[misc]
        activity_fake.forget_instance(INSTANCE_ID)
        self.addCleanup(activity_fake.forget_instance, INSTANCE_ID)  # type: ignore[attr-defined]


@override_settings(TEST=False, SOCIAL_AUTH_DISCORD_KEY=None)
class ActivityFakeInertTests(FakeCleanupMixin, TestCase):
    def test_answers_nothing(self) -> None:
        self.assertIsNone(activity_fake.answer("POST", "/oauth2/token", OAUTH))
        self.assertIsNone(activity_fake.answer("GET", "/users/@me", ME))
        self.assertIsNone(activity_fake.answer("GET", INSTANCE_PATH, {}))

    def test_register_instance_stores_nothing(self) -> None:
        activity_fake.register_instance(INSTANCE_ID, "1", "2", [DISCORD_ID])
        with override_settings(TEST=True, RELEASE=False):
            self.assertIsNone(activity_fake.answer("GET", INSTANCE_PATH, {}))

    def test_client_id_is_the_configured_value(self) -> None:
        self.assertIsNone(activity_fake.client_id())
        with override_settings(SOCIAL_AUTH_DISCORD_KEY="555"):
            self.assertEqual(activity_fake.client_id(), "555")

    @patch("discordbot.activity.session.requests.request")
    def test_discord_json_still_calls_discord_for_fake_codes(
        self, request: MagicMock
    ) -> None:
        request.return_value = _upstream_response()
        self.assertEqual(
            discord_json("POST", "/oauth2/token", **OAUTH), {"upstream": True}
        )
        request.assert_called_once()

    @override_settings(TEST=True, RELEASE=True)
    def test_release_builds_stay_inert(self) -> None:
        self.assertFalse(activity_fake.active())
        self.assertIsNone(activity_fake.answer("POST", "/oauth2/token", OAUTH))


@override_settings(TEST=True, RELEASE=False, SOCIAL_AUTH_DISCORD_KEY=None)
class ActivityFakeActiveTests(FakeCleanupMixin, TestCase):
    def test_answers_the_three_session_calls(self) -> None:
        self.assertEqual(
            activity_fake.answer("POST", "/oauth2/token", OAUTH),
            {"access_token": f"e2e-{DISCORD_ID}"},
        )
        self.assertEqual(
            activity_fake.answer("GET", "/users/@me", ME), {"id": DISCORD_ID}
        )
        activity_fake.register_instance(INSTANCE_ID, "11", "22", [DISCORD_ID])
        self.assertEqual(
            activity_fake.answer("GET", INSTANCE_PATH, {}),
            {
                "id": INSTANCE_ID,
                "users": [DISCORD_ID],
                "location": {"kind": "gc", "guild_id": "11", "channel_id": "22"},
            },
        )

    def test_real_identities_fall_through(self) -> None:
        self.assertIsNone(
            activity_fake.answer("POST", "/oauth2/token", {"data": {"code": "abc"}})
        )
        self.assertIsNone(
            activity_fake.answer(
                "GET", "/users/@me", {"headers": {"Authorization": "Bearer real"}}
            )
        )
        self.assertIsNone(activity_fake.answer("GET", INSTANCE_PATH, {}))
        self.assertIsNone(activity_fake.answer("GET", "/users/@me/guilds", ME))

    def test_client_id_falls_back_only_when_unconfigured(self) -> None:
        self.assertEqual(activity_fake.client_id(), activity_fake.FAKE_CLIENT_ID)
        with override_settings(SOCIAL_AUTH_DISCORD_KEY="555"):
            self.assertEqual(activity_fake.client_id(), "555")

    @patch("discordbot.activity.session.requests.request")
    def test_discord_json_short_circuits_fake_calls_only(
        self, request: MagicMock
    ) -> None:
        request.return_value = _upstream_response()
        self.assertEqual(
            discord_json("POST", "/oauth2/token", **OAUTH),
            {"access_token": f"e2e-{DISCORD_ID}"},
        )
        request.assert_not_called()
        self.assertEqual(
            discord_json("POST", "/oauth2/token", data={"code": "real"}),
            {"upstream": True},
        )
        request.assert_called_once()


@override_settings(
    TEST=True,
    RELEASE=False,
    SOCIAL_AUTH_DISCORD_KEY=None,
    DISCORD_ACTIVITY_ENABLED=True,
)
class ActivityFakeSessionTests(ClearIntentsMixin, FakeCleanupMixin, TestCase):
    intent_user_ids: ClassVar[tuple[str, ...]] = (DISCORD_ID,)

    def setUp(self) -> None:
        super().setUp()
        self.user = CustomUser.objects.create_user(
            username="fake-activity", discordId=DISCORD_ID
        )
        self.tournament = Tournament.objects.create(
            name="Fake Activity", date_played=date.today()
        )
        team = Team.objects.create(
            name="A", tournament=self.tournament, captain=self.user
        )
        self.hero = HeroDraft.objects.create(
            game=Game.objects.create(tournament=self.tournament)
        )
        DraftTeam.objects.create(draft=self.hero, tournament_team=team)
        DraftActivityChannel.objects.create(
            guild_id="11", channel_id="22", draft=self.hero
        )

    @patch("discordbot.activity.session.requests.request")
    @patch("discordbot.activity.session._rate_limited_request")
    def test_session_verifies_without_reaching_discord(
        self, bot_request: MagicMock, request: MagicMock
    ) -> None:
        activity_fake.register_instance(INSTANCE_ID, "11", "22", [DISCORD_ID])
        response = APIClient().post(
            "/api/discord/activity/session/",
            {
                "code": activity_fake.fake_code(DISCORD_ID),
                "instance_id": INSTANCE_ID,
                "mode": "first",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["tournament_id"], self.tournament.pk)
        self.assertEqual(response.data["scope"], "tournament")
        self.assertEqual(response.data["user"]["pk"], self.user.pk)
        request.assert_not_called()
        bot_request.assert_not_called()

    @patch("discordbot.activity.session.requests.request")
    @patch("discordbot.activity.session._rate_limited_request")
    def test_unregistered_fake_instance_fails_without_reaching_discord(
        self, bot_request: MagicMock, request: MagicMock
    ) -> None:
        response = APIClient().post(
            "/api/discord/activity/session/",
            {
                "code": activity_fake.fake_code(DISCORD_ID),
                "instance_id": "e2e-unregistered",
                "mode": "first",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.content)
        request.assert_not_called()
        bot_request.assert_not_called()


@override_settings(
    TEST=True,
    RELEASE=False,
    SOCIAL_AUTH_DISCORD_KEY=None,
    DISCORD_ACTIVITY_ENABLED=True,
)
class ActivitySetupThenResetTests(TestCase):
    """Playwright workers share one backend: another spec's reset can land mid-launch."""

    def setUp(self) -> None:
        captain = CustomUser.objects.create_user(
            username="activity-captain", discordId=DISCORD_ID
        )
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
        self.addCleanup(redis_client.delete, intent_key(DISCORD_ID))

    @patch("discordbot.activity.session.requests.request")
    @patch("discordbot.activity.session._rate_limited_request")
    def test_session_verifies_after_a_reset_flushes_the_cache(
        self, bot_request: MagicMock, request: MagicMock
    ) -> None:
        with patch("tests.test_discord_activity.isTestEnvironment", return_value=True):
            setup = discord_activity_setup(
                APIRequestFactory().post("/api/tests/discord-activity/setup/")
            )
        self.assertEqual(setup.status_code, 200, setup.data)
        self.addCleanup(activity_fake.forget_instance, setup.data["instance_id"])

        flush_redis_cache()

        response = APIClient().post(
            "/api/discord/activity/session/",
            {
                "code": setup.data["code"],
                "instance_id": setup.data["instance_id"],
                "mode": "first",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["user"]["pk"], setup.data["user_id"])
        request.assert_not_called()
        bot_request.assert_not_called()


@override_settings(
    TEST=True,
    RELEASE=False,
    SOCIAL_AUTH_DISCORD_KEY=None,
    DISCORD_ACTIVITY_ENABLED=True,
)
class ConcurrentActivitySetupTests(TestCase):
    """Parallel Playwright workers each stage a launch against the same game."""

    def setUp(self) -> None:
        captain = CustomUser.objects.create_user(
            username="activity-captain", discordId=DISCORD_ID
        )
        rival = CustomUser.objects.create_user(username="activity-rival")
        tournament = Tournament.objects.create(
            name=ACTIVITY_BRACKET_CONFIG.name, date_played=date.today()
        )
        self.game = Game.objects.create(
            tournament=tournament,
            status="pending",
            radiant_team=Team.objects.create(
                name="R", tournament=tournament, captain=captain
            ),
            dire_team=Team.objects.create(
                name="D", tournament=tournament, captain=rival
            ),
        )
        self.addCleanup(redis_client.delete, intent_key(DISCORD_ID))

    def _setup(self) -> dict[str, Any]:
        with patch("tests.test_discord_activity.isTestEnvironment", return_value=True):
            response = discord_activity_setup(
                APIRequestFactory().post("/api/tests/discord-activity/setup/")
            )
        self.assertEqual(response.status_code, 200, response.data)
        self.addCleanup(activity_fake.forget_instance, response.data["instance_id"])
        return response.data

    def _session(self, setup: dict[str, Any]) -> None:
        response = APIClient().post(
            "/api/discord/activity/session/",
            {
                "code": setup["code"],
                "instance_id": setup["instance_id"],
                "mode": "first",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)

    @patch("discordbot.activity.session.requests.request")
    @patch("discordbot.activity.session._rate_limited_request")
    def test_a_second_launch_leaves_the_first_session_alive(
        self, bot_request: MagicMock, request: MagicMock
    ) -> None:
        first = self._setup()
        self._session(first)

        second = self._setup()

        self.assertNotEqual(first["channel_id"], second["channel_id"])
        self.assertEqual(first["herodraft_id"], second["herodraft_id"])
        self.assertTrue(
            DraftActivityInstance.objects.filter(
                instance_id=first["instance_id"]
            ).exists()
        )
        self._session(second)
        request.assert_not_called()
        bot_request.assert_not_called()

    def test_reuses_a_draft_a_concurrent_launch_created(self) -> None:
        real_get = QuerySet.get
        raced = False

        def get_after_rival_insert(qs: QuerySet, *args: Any, **kwargs: Any) -> Any:
            nonlocal raced
            if qs.model is HeroDraft and not raced:
                raced = True
                rival = HeroDraft.objects.create(
                    game=self.game, state="waiting_for_captains"
                )
                DraftTeam.objects.create(
                    draft=rival, tournament_team=self.game.radiant_team
                )
                DraftTeam.objects.create(
                    draft=rival, tournament_team=self.game.dire_team
                )
                raise HeroDraft.DoesNotExist
            return real_get(qs, *args, **kwargs)

        with patch.object(QuerySet, "get", get_after_rival_insert):
            setup = self._setup()

        self.assertTrue(raced)
        draft = HeroDraft.objects.get(game=self.game)
        self.assertEqual(setup["herodraft_id"], draft.pk)
        self.assertEqual(draft.draft_teams.count(), 2)
