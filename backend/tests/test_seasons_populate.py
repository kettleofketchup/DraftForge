import ipaddress
import socket
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League, LeagueUser
from league.permissions import has_league_admin_access, has_league_staff_access
from notifications.models import NotificationPreference
from org.models import Organization
from seasons.api_schemas import TeamDecision
from seasons.models import (
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonNotice,
    SeasonTeam,
    SeasonTeamMember,
    SeasonTemplate,
)
from seasons.notices.reminders import create_due_reminders
from seasons.notices.schemas import (
    MessageConfig,
    NotificationConfig,
    default_notifications,
    disabled_notifications,
)
from seasons.notices.targets import validate_targets
from seasons.permissions import build_match_viewer, can_register, has_conflict
from seasons.services import reschedule
from seasons.services.lifecycle import transition
from seasons.services.notifications import my_notification_state, set_updates_muted
from seasons.services.registration import decide
from tests.data.seasons import (
    DEMO_SCENARIOS,
    SCENARIOS,
    SEASON_DISABLED_LEAGUES,
    SEASON_LEAGUES,
    SEASON_ORGS,
    SEASON_USERS,
    TEMPLATES_CHANNEL_ID,
    TEMPLATES_GUILD_ID,
    TEMPLATES_PING_ROLE_ID,
)
from tests.populate.seasons import populate_seasons_data, reset_season_scenario

_REAL_CONNECT = socket.socket.connect
_ORG_PKS = {1300, 1301, 1302, 1305}
_LEAGUE_PKS = {*range(1300, 1306), 1310, 1311}
_USER_PKS = {*range(13000, 13150), *range(13250, 13300)}


def _counts() -> dict[str, int]:
    org_pks = [o.pk for o in SEASON_ORGS.values()]
    return {
        "orgs": Organization.objects.filter(pk__in=org_pks).count(),
        "users": CustomUser.objects.filter(pk__in=_USER_PKS).count(),
        "seasons": Season.objects.filter(league__organization_id__in=org_pks).count(),
        "teams": SeasonTeam.objects.filter(
            season__league__organization_id__in=org_pks
        ).count(),
        "members": SeasonTeamMember.objects.filter(
            season__league__organization_id__in=org_pks
        ).count(),
        "matches": SeasonMatch.objects.filter(
            season__league__organization_id__in=org_pks
        ).count(),
        "proposals": RescheduleProposal.objects.filter(
            match__season__league__organization_id__in=org_pks
        ).count(),
        "league_users": LeagueUser.objects.filter(league__in=_LEAGUE_PKS).count(),
        "templates": SeasonTemplate.objects.filter(league__in=_LEAGUE_PKS).count(),
    }


def _user(data: dict[str, Any], key: str) -> CustomUser:
    return CustomUser.objects.get(pk=data["users"][key]["pk"])


def _team_of(user: CustomUser, season_pk: int) -> int:
    return SeasonTeam.objects.get(season_id=season_pk, captain=user).pk


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class SeasonPopulateTests(TestCase):
    def test_reserved_pks(self) -> None:
        populate_seasons_data()
        self.assertEqual(
            set(
                Organization.objects.filter(
                    name__startswith="Season Fixture"
                ).values_list("pk", flat=True)
            ),
            _ORG_PKS,
        )
        self.assertEqual(
            set(
                League.objects.filter(name__startswith="Season Fixture").values_list(
                    "pk", flat=True
                )
            ),
            _LEAGUE_PKS,
        )
        expected = {
            u.pk: u.username for users in SEASON_USERS.values() for u in users.values()
        }
        self.assertLessEqual(set(expected), _USER_PKS)
        self.assertEqual(
            dict(
                CustomUser.objects.filter(pk__in=expected).values_list("pk", "username")
            ),
            expected,
        )
        self.assertTrue(all(name.startswith("season_") for name in expected.values()))
        for season in Season.objects.filter(league__organization_id__in=_ORG_PKS):
            self.assertTrue(season.name.startswith("Season "))
            for team in season.teams.all():
                self.assertTrue(team.name.startswith("Season "))

    def test_idempotent(self) -> None:
        populate_seasons_data()
        first = _counts()
        populate_seasons_data()
        self.assertEqual(_counts(), first)
        populate_seasons_data(force=True)
        self.assertEqual(_counts(), first)
        self.assertEqual(first["seasons"], 4)
        self.assertEqual(first["templates"], 1)

    def test_offline(self) -> None:
        public: list[object] = []

        def connect(sock: socket.socket, address: object) -> None:
            if isinstance(address, tuple):
                try:
                    if ipaddress.ip_address(address[0]).is_global:
                        public.append(address)
                        raise OSError("network disabled in populate test")
                except ValueError:
                    pass
            _REAL_CONNECT(sock, address)

        with (
            patch.object(socket.socket, "connect", connect),
            patch("celery.app.task.Task.apply_async") as publish,
            patch("discordbot.dm.send.send_dm") as dm,
            patch("requests.sessions.Session.request") as http,
            self.captureOnCommitCallbacks(execute=True),
        ):
            populate_seasons_data(force=True)
        self.assertEqual(public, [])
        publish.assert_not_called()
        dm.assert_not_called()
        http.assert_not_called()

    def test_scenario_seasons_send_no_messages(self) -> None:
        for scenario in (*SCENARIOS, *DEMO_SCENARIOS):
            with self.subTest(scenario=scenario):
                reset_season_scenario(scenario)
                self.assertFalse(SeasonNotice.objects.exists())
        seasons = list(Season.objects.exclude(league_id=SEASON_LEAGUES["templates"].pk))
        self.assertEqual(len(seasons), 5)
        for season in seasons:
            with self.subTest(season=season.name):
                self.assertEqual(season.notifications, disabled_notifications())

    def test_each_scenario_resets(self) -> None:
        for scenario in SCENARIOS:
            first = reset_season_scenario(scenario)
            second = reset_season_scenario(scenario)
            self.assertNotEqual(first["season_pk"], second["season_pk"])
            self.assertEqual(first["league_pk"], second["league_pk"])
            self.assertEqual(
                Season.objects.filter(league_id=second["league_pk"]).count(), 1
            )
        self._check_registration(reset_season_scenario("registration"))
        self._check_regular(reset_season_scenario("regular"))
        self._check_playoffs(reset_season_scenario("playoffs"))
        self._check_templates(reset_season_scenario("templates"))

    def _check_common(self, data: dict[str, Any]) -> Season:
        season = Season.objects.get(pk=data["season_pk"])
        league = League.objects.get(pk=data["league_pk"])
        disabled = League.objects.get(pk=data["disabled_league_pk"])
        self.assertTrue(LeagueSeasonSettings.objects.get(league=league).enabled)
        self.assertFalse(LeagueSeasonSettings.objects.get(league=disabled).enabled)
        self.assertEqual(disabled.organization_id, league.organization_id)
        admin, staff, outsider = (
            _user(data, k) for k in ("admin", "staff", "outsider")
        )
        self.assertTrue(has_league_admin_access(admin, league))
        self.assertTrue(has_league_admin_access(admin, disabled))
        self.assertTrue(has_league_staff_access(staff, league))
        self.assertFalse(has_league_admin_access(staff, league))
        self.assertFalse(SeasonTeamMember.objects.filter(user=staff).exists())
        self.assertFalse(
            outsider.org_memberships.filter(
                organization_id=league.organization_id
            ).exists()
        )
        self.assertFalse(LeagueUser.objects.filter(user=outsider).exists())
        for match in SeasonMatch.objects.filter(season=season, team_b__isnull=False):
            self.assertFalse(has_conflict(staff, match))
        return season

    def _check_registration(self, data: dict[str, Any]) -> None:
        season = self._check_common(data)
        now = timezone.now()
        self.assertEqual(season.status, "registration_open")
        self.assertIsNotNone(season.season_starts_at)
        self.assertGreater(season.season_starts_at, now)
        self.assertGreater(season.roster_lock_at, now)
        self.assertEqual((season.roster_min, season.roster_max), (2, 3))
        teams = {t.status: t for t in season.teams.all()}
        self.assertEqual(sorted(teams), ["approved", "pending"])
        for team in teams.values():
            self.assertGreaterEqual(
                team.members.filter(active=True).count(), season.roster_min
            )
        self.assertEqual(teams["approved"].captain_id, data["users"]["captainB"]["pk"])
        self.assertEqual(teams["pending"].captain_id, data["users"]["captainA"]["pk"])
        pending_member = _user(data, "pendingMember")
        self.assertTrue(
            teams["pending"].members.filter(user=pending_member, active=True).exists()
        )
        self.assertNotEqual(teams["pending"].captain_id, pending_member.pk)
        self.assertFalse(can_register(_user(data, "outsider"), season, now))
        self.assertTrue(can_register(_user(data, "freeCaptain"), season, now))
        self.assertTrue(can_register(_user(data, "member"), season, now))
        admin = _user(data, "admin")
        decide(teams["pending"], admin, TeamDecision(status="approved"))
        season = transition(season, "registration_closed", admin)
        season = transition(season, "regular_season", admin)
        self.assertEqual(season.status, "regular_season")
        self.assertTrue(SeasonMatch.objects.filter(season=season).exists())

    def _check_regular(self, data: dict[str, Any]) -> None:
        season = self._check_common(data)
        now = timezone.now()
        self.assertEqual(season.status, "regular_season")
        self.assertEqual(
            (season.format, season.match_best_of, season.swiss_rounds), ("swiss", 2, 5)
        )
        self.assertEqual(season.teams.filter(status="approved").count(), 6)
        round_one = SeasonMatch.objects.filter(season=season, round=1)
        self.assertFalse(round_one.exclude(status="completed").exists())
        p1, p2, p3 = SeasonMatch.objects.filter(season=season, round=2).order_by(
            "position"
        )
        self.assertEqual(p1.status, "reported")
        self.assertEqual(p2.status, "scheduled")
        self.assertLess(p2.scheduled_at, now)
        self.assertIsNotNone(p2.team_a_id)
        self.assertIsNotNone(p2.team_b_id)
        proposal = RescheduleProposal.objects.get(match=p3, status="pending")
        self.assertGreaterEqual(proposal.proposed_at, now + timedelta(days=1))
        self.assertGreater(p3.default_slot_at, now)
        self.assertGreater(p3.scheduled_at, proposal.proposed_at)
        self.assertLessEqual(
            abs(proposal.proposed_at - p3.default_slot_at),
            timedelta(days=season.reschedule_window_days),
        )
        captains = {
            k: _user(data, k) for k in ("captainA", "captainB", "captainC", "captainD")
        }
        teams = {k: _team_of(u, season.pk) for k, u in captains.items()}
        self.assertEqual(len(set(teams.values())), 4)
        self.assertEqual(teams["captainA"], p1.team_a_id)
        self.assertEqual(teams["captainB"], p2.team_a_id)
        self.assertEqual(
            (teams["captainC"], teams["captainD"]), (p3.team_a_id, p3.team_b_id)
        )
        self.assertEqual(proposal.proposed_by_team_id, p3.team_a_id)
        self.assertEqual(p1.reported_by_team_id, p1.team_a_id)
        self.assertTrue(
            reschedule.can_respond(
                build_match_viewer(captains["captainD"], season), p3, season, now
            )
        )
        captain_pks = {
            u.pk
            for role, u in SEASON_USERS["regular"].items()
            if role.endswith("_captain")
        }
        self.assertTrue({u.pk for u in captains.values()} <= captain_pks)

    def _check_playoffs(self, data: dict[str, Any]) -> None:
        season = self._check_common(data)
        now = timezone.now()
        self.assertEqual(season.status, "playoffs")
        self.assertEqual(season.teams.filter(status="approved").count(), 4)
        self.assertFalse(
            SeasonMatch.objects.filter(season=season, stage="regular")
            .exclude(status="completed")
            .exists()
        )
        semis = list(
            SeasonMatch.objects.filter(
                season=season, stage="playoff", round=1
            ).order_by("position")
        )
        self.assertEqual(len(semis), 2)
        for semi in semis:
            self.assertEqual(semi.status, "scheduled")
            self.assertLess(semi.scheduled_at, now)
            self.assertIsNotNone(semi.team_b_id)
        final = SeasonMatch.objects.get(season=season, stage="playoff", round=2)
        self.assertLess(final.default_slot_at, now)
        users = {
            k: _team_of(_user(data, k), season.pk)
            for k in ("captainA", "captainB", "captainC", "captainD")
        }
        self.assertEqual(
            (
                users["captainA"],
                users["captainB"],
                users["captainC"],
                users["captainD"],
            ),
            (
                semis[0].team_a_id,
                semis[0].team_b_id,
                semis[1].team_a_id,
                semis[1].team_b_id,
            ),
        )

    def _check_templates(self, data: dict[str, Any]) -> None:
        season = self._check_common(data)
        now = timezone.now()
        self.assertEqual(season.status, "regular_season")
        self.assertEqual(season.notifications, default_notifications())
        self.assertEqual(season.teams.filter(status="approved").count(), 4)
        matches = SeasonMatch.objects.filter(season=season)
        self.assertEqual(matches.count(), 2)
        for match in matches:
            self.assertGreater(match.scheduled_at, now + timedelta(days=4))
        create_due_reminders(now)
        self.assertFalse(SeasonNotice.objects.exists())
        template = SeasonTemplate.objects.get(league_id=data["league_pk"])
        self.assertEqual(template.pk, data["template_pk"])
        self.assertTrue(template.is_default)
        self.assertEqual((template.format, template.swiss_rounds), ("swiss", 3))
        self.assertEqual(
            season.league.organization.discord_server_id, TEMPLATES_GUILD_ID
        )
        player = _user(data, "player")
        self.assertTrue(
            SeasonTeamMember.objects.filter(
                team__season=season, user=player, active=True
            ).exists()
        )
        self.assertFalse(season.teams.filter(captain=player).exists())

    def test_templates_reset_serves_discord_from_the_cache(self) -> None:
        keys = [
            f"discord_channels_{TEMPLATES_GUILD_ID}",
            f"discord_roles_{TEMPLATES_GUILD_ID}",
            f"discord_perm_fixture:{TEMPLATES_GUILD_ID}",
        ]
        cache.delete_many(keys)
        self.addCleanup(cache.delete_many, keys)
        with patch("requests.sessions.Session.request") as http:
            data = reset_season_scenario("templates")
            self.assertEqual(set(cache.get_many(keys)), set(keys))
            league = League.objects.get(pk=data["league_pk"])
            validate_targets(
                league,
                NotificationConfig(
                    channel_id=TEMPLATES_CHANNEL_ID,
                    messages=[
                        MessageConfig(
                            key="season.match_reminder",
                            delivery="both",
                            mention_role_id=TEMPLATES_PING_ROLE_ID,
                        )
                    ],
                ),
                None,
            )
            client = APIClient()
            client.force_authenticate(_user(data, "admin"))
            response = client.post(
                f"/api/leagues/{league.pk}/seasons/discord/permission-checks/",
                {
                    "checks": [
                        {
                            "key": "default",
                            "action": "announcement",
                            "channel_id": TEMPLATES_CHANNEL_ID,
                        }
                    ]
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["checks"][0]["status"], "verified")
        http.assert_not_called()

    def test_templates_reset_restores_templates_and_mutes(self) -> None:
        data = reset_season_scenario("templates")
        league = League.objects.get(pk=data["league_pk"])
        player = _user(data, "player")
        SeasonTemplate.objects.filter(league=league).update(is_default=False)
        SeasonTemplate.objects.create(
            league=league, name="Extra", is_default=True, timezone="UTC"
        )
        set_updates_muted(player, league.organization, True)
        # Fill cacheops, so a stale row would be seen below.
        list(NotificationPreference.objects.filter(user=player))

        again = reset_season_scenario("templates")

        self.assertEqual(
            list(
                SeasonTemplate.objects.filter(league=league).values_list(
                    "pk", "is_default"
                )
            ),
            [(again["template_pk"], True)],
        )
        self.assertEqual(list(NotificationPreference.objects.filter(user=player)), [])
        self.assertFalse(
            my_notification_state(player, league.organization).updates_muted
        )

    def test_stable_identities_across_resets(self) -> None:
        for scenario in SCENARIOS:
            first = reset_season_scenario(scenario)
            second = reset_season_scenario(scenario)
            for key in ("admin", "staff", "outsider"):
                self.assertEqual(first["users"][key], second["users"][key])
            if scenario not in ("regular", "templates"):
                self.assertEqual(first["users"], second["users"])

    def test_reset_is_scoped_to_its_scenario(self) -> None:
        populate_seasons_data()

        def snapshot() -> dict[str, tuple[int, int]]:
            out: dict[str, tuple[int, int]] = {}
            for scenario in SCENARIOS:
                season = Season.objects.get(league_id=SEASON_LEAGUES[scenario].pk)
                out[scenario] = (
                    season.pk,
                    SeasonMatch.objects.filter(season=season).count(),
                )
            return out

        for scenario in SCENARIOS:
            before = snapshot()
            reset_season_scenario(scenario)
            after = snapshot()
            self.assertNotEqual(before[scenario][0], after[scenario][0])
            for other in SCENARIOS:
                if other != scenario:
                    self.assertEqual(before[other], after[other])
        for fixture in SEASON_DISABLED_LEAGUES.values():
            LeagueSeasonSettings.objects.filter(league_id=fixture.pk).update(
                enabled=True
            )
        reset_season_scenario("regular")
        enabled = dict(
            LeagueSeasonSettings.objects.filter(
                league_id__in=[f.pk for f in SEASON_DISABLED_LEAGUES.values()]
            ).values_list("league_id", "enabled")
        )
        self.assertEqual(
            enabled,
            {
                SEASON_DISABLED_LEAGUES["registration"].pk: True,
                SEASON_DISABLED_LEAGUES["regular"].pk: False,
                SEASON_DISABLED_LEAGUES["playoffs"].pk: True,
                SEASON_DISABLED_LEAGUES["templates"].pk: True,
            },
        )

    def test_user_collision_cannot_overwrite_another_fixture(self) -> None:
        user = CustomUser.objects.create(pk=13000, username="not_a_season_fixture")
        with self.assertRaisesMessage(ValueError, "season_fixture_user_collision"):
            reset_season_scenario("registration")
        user.refresh_from_db()
        self.assertEqual(user.username, "not_a_season_fixture")

    @override_settings(ROOT_URLCONF="tests.urls")
    def test_reset_endpoint(self) -> None:
        response = self.client.post(
            "/seasons/reset/", {"scenario": "regular"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            set(body), {"league_pk", "disabled_league_pk", "season_pk", "users"}
        )
        self.assertEqual(
            set(body["users"]),
            {
                "admin",
                "staff",
                "captainA",
                "captainB",
                "captainC",
                "captainD",
                "outsider",
            },
        )
        bad = self.client.post(
            "/seasons/reset/", {"scenario": "nope"}, content_type="application/json"
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json(), {"code": "unknown_season_scenario"})

    @override_settings(ROOT_URLCONF="tests.urls")
    def test_templates_reset_endpoint(self) -> None:
        response = self.client.post(
            "/seasons/reset/",
            {"scenario": "templates"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["channel_id"], TEMPLATES_CHANNEL_ID)
        self.assertTrue(SeasonTemplate.objects.filter(pk=body["template_pk"]).exists())
        self.assertIn("player", body["users"])

    @override_settings(TEST=False, ROOT_URLCONF="tests.urls")
    def test_reset_endpoint_is_denied_in_production(self) -> None:
        response = self.client.post(
            "/seasons/reset/", {"scenario": "regular"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Season.objects.exists())

    @override_settings(TEST=False)
    def test_production_population_is_denied(self) -> None:
        with self.assertRaises(ValueError):
            populate_seasons_data()
        self.assertFalse(Organization.objects.filter(pk=1300).exists())
