from datetime import timedelta
from typing import Any

from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from league.models import League
from seasons.models import Division, LeagueSeasonSettings, Season, SeasonLog
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import (
    make_closed_season,
    make_org_member,
    make_season,
    make_team,
    start_season,
)
from seasons.tests.test_permissions_matrix import (
    MatrixCase,
    division_url,
    divisions_url,
    season_url,
    seasons_url,
)

VIEWER_FLAGS: dict[str, tuple[bool, bool]] = {
    "anon": (False, False),
    "user": (False, False),
    "member": (False, False),
    "staff": (False, True),
    "departed_staff": (False, False),
    "league_admin": (True, True),
    "org_admin": (True, True),
    "site_admin": (True, True),
}

ORG_MEMBER_ROLES: frozenset[str] = frozenset(
    {"member", "staff", "league_admin", "org_admin"}
)


class SeasonApiTest(MatrixCase):
    def admin(self) -> APIClient:
        return self.client_for("league_admin")

    def create(self, league: League | None = None, **body: object) -> dict[str, Any]:
        response = self.admin().post(
            seasons_url(league or self.league), body, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def patch(self, season: Season, **body: object) -> Any:
        return self.admin().patch(season_url(season), body, format="json")

    def assert_code(self, response: Any, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(set(response.json()), {"detail", "code"})
        self.assertEqual(response.json()["code"], code)

    def test_create_assigns_number_and_default_division(self) -> None:
        first = self.create()
        second = self.create()
        self.assertEqual((first["number"], second["number"]), (1, 2))
        self.assertEqual(first["name"], "Season 1")
        self.assertEqual(first["status"], "draft")
        for data in (first, second):
            divisions = Division.objects.filter(season_id=data["pk"])
            self.assertEqual(divisions.count(), 1)
            default = divisions.get()
            self.assertTrue(default.is_default)
            self.assertEqual(default.name, "Main")
            self.assertEqual([d["name"] for d in data["divisions"]], ["Main"])
        self.assertEqual(
            SeasonLog.objects.filter(
                season_id=first["pk"], action="season_created"
            ).count(),
            1,
        )
        self.assertEqual(
            Season.objects.get(pk=first["pk"]).created_by, self.roles["league_admin"]
        )

    def test_create_requires_enabled(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        response = self.admin().post(seasons_url(self.league), {}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Season.objects.filter(league=self.league).exists())

    def test_create_copies_league_timezone(self) -> None:
        League.objects.filter(pk=self.league.pk).update(timezone="Europe/Berlin")
        self.assertEqual(self.create()["timezone"], "Europe/Berlin")
        self.assertEqual(self.create(timezone="Asia/Tokyo")["timezone"], "Asia/Tokyo")

    def test_create_copies_utc_when_league_timezone_invalid(self) -> None:
        League.objects.filter(pk=self.league.pk).update(timezone="Mars/Olympus")
        with capture_logs() as logs:
            data = self.create()
        self.assertEqual(data["timezone"], "UTC")
        warnings = [e for e in logs if e["event"] == "season_league_timezone_invalid"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["log_level"], "warning")

    def test_invalid_timezone_rejected_on_write(self) -> None:
        response = self.admin().post(
            seasons_url(self.league), {"timezone": "Mars/Olympus"}, format="json"
        )
        self.assert_code(response, 400, "invalid_timezone")
        season = make_season(self.league)
        self.assert_code(
            self.patch(season, timezone="Nowhere/Land"), 400, "invalid_timezone"
        )

    def test_tiebreaker_default_by_format(self) -> None:
        rr = self.create()
        self.assertEqual(
            rr["tiebreakers"], ["head_to_head", "game_diff", "buchholz_or_sb"]
        )
        swiss = self.create(format="swiss", swiss_rounds=5)
        self.assertEqual(
            swiss["tiebreakers"], ["buchholz_or_sb", "game_diff", "head_to_head"]
        )
        season = Season.objects.get(pk=rr["pk"])
        response = self.patch(season, format="swiss", swiss_rounds=4)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json()["tiebreakers"],
            ["buchholz_or_sb", "game_diff", "head_to_head"],
        )
        custom = ["game_wins", "head_to_head"]
        other = make_season(self.league, tiebreakers=custom)
        response = self.patch(other, format="swiss", swiss_rounds=4)
        self.assertEqual(response.json()["tiebreakers"], custom)

    def test_swiss_requires_swiss_rounds(self) -> None:
        response = self.admin().post(
            seasons_url(self.league), {"format": "swiss"}, format="json"
        )
        self.assert_code(response, 400, "swiss_rounds_required")
        season = make_season(self.league)
        self.assert_code(
            self.patch(season, format="swiss"), 400, "swiss_rounds_required"
        )

    def test_date_ordering_enforced(self) -> None:
        now = timezone.now()
        response = self.admin().post(
            seasons_url(self.league),
            {
                "registration_closes_at": (now + timedelta(days=5)).isoformat(),
                "roster_lock_at": (now + timedelta(days=4)).isoformat(),
            },
            format="json",
        )
        self.assert_code(response, 400, "invalid_dates")
        season = make_season(
            self.league,
            registration_opens_at=now,
            season_starts_at=now + timedelta(days=10),
        )
        self.assert_code(
            self.patch(
                season, registration_closes_at=(now + timedelta(days=11)).isoformat()
            ),
            400,
            "invalid_dates",
        )
        ok = self.patch(
            season, registration_closes_at=(now + timedelta(days=3)).isoformat()
        )
        self.assertEqual(ok.status_code, 200, ok.content)

    def test_description_cleaned(self) -> None:
        data = self.create(description="<p>Hi</p><script>alert(1)</script>")
        self.assertNotIn("<script>", data["description"])
        self.assertIn("<p>Hi</p>", data["description"])
        season = Season.objects.get(pk=data["pk"])
        response = self.patch(season, description="<img src=x onerror=alert(1)>")
        self.assertNotIn("onerror", response.json()["description"])

    def test_mmr_caps_round_trip_and_bounds(self) -> None:
        data = self.create(team_mmr_total_cap=500000, player_mmr_cap=20000)
        self.assertEqual(data["team_mmr_total_cap"], 500000)
        self.assertEqual(data["player_mmr_cap"], 20000)
        self.assertIsNone(self.create()["team_mmr_total_cap"])
        season = Season.objects.get(pk=data["pk"])
        cleared = self.patch(season, team_mmr_total_cap=None, player_mmr_cap=5000)
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertIsNone(cleared.json()["team_mmr_total_cap"])
        self.assertEqual(cleared.json()["player_mmr_cap"], 5000)
        for body in (
            {"team_mmr_total_cap": 500001},
            {"team_mmr_total_cap": 0},
            {"player_mmr_cap": 20001},
            {"player_mmr_cap": 0},
        ):
            with self.subTest(body=body):
                self.assertEqual(self.patch(season, **body).status_code, 400)
                response = self.admin().post(
                    seasons_url(self.league), body, format="json"
                )
                self.assertEqual(response.status_code, 400, response.content)
        season.refresh_from_db()
        self.assertEqual(season.player_mmr_cap, 5000)

    def test_freeze_rules(self) -> None:
        season = make_season(self.league)
        response = self.patch(season, format="double_round_robin", roster_max=6)
        self.assertEqual(response.status_code, 200, response.content)

        Season.objects.filter(pk=season.pk).update(status="registration_open")
        self.assertEqual(self.patch(season, roster_max=8).status_code, 200)
        self.assertEqual(
            self.patch(season, format="swiss", swiss_rounds=3).status_code, 200
        )
        make_team(season, make_org_member(self.org), status="approved")
        self.assert_code(
            self.patch(season, format="single_round_robin"), 400, "season_frozen"
        )
        self.assertEqual(self.patch(season, format="swiss").status_code, 200)
        capped = self.patch(season, team_mmr_total_cap=25000, player_mmr_cap=6500)
        self.assertEqual(capped.status_code, 200, capped.content)
        self.assertEqual(capped.json()["team_mmr_total_cap"], 25000)
        self.assertEqual(capped.json()["player_mmr_cap"], 6500)

        Season.objects.filter(pk=season.pk).update(
            status="registration_closed", playoff_size=4
        )
        for body in (
            {"format": "double_round_robin"},
            {"roster_max": 9},
            {"match_best_of": 3},
            {"team_mmr_total_cap": 20000},
            {"player_mmr_cap": 6000},
        ):
            with self.subTest(body=body):
                self.assert_code(self.patch(season, **body), 400, "season_frozen")
        renamed = self.patch(
            season,
            name="Renamed",
            description="New",
            season_starts_at=(timezone.now() + timedelta(days=30)).isoformat(),
        )
        self.assertEqual(renamed.status_code, 200, renamed.content)
        self.assert_code(self.patch(season, playoff_size=8), 400, "season_frozen")
        lowered = self.patch(season, playoff_size=2)
        self.assertEqual(lowered.status_code, 200, lowered.content)
        self.assertEqual(self.patch(season, playoff_size=0).json()["playoff_size"], 0)
        self.assert_code(
            self.patch(season, playoff_size=0, roster_max=9), 400, "season_frozen"
        )

        Season.objects.filter(pk=season.pk).update(status="cancelled", playoff_size=4)
        self.assert_code(self.patch(season, playoff_size=2), 400, "season_frozen")
        self.assertEqual(self.patch(season, name="History").status_code, 200)

    def test_oversized_strings_rejected(self) -> None:
        cases = [
            (seasons_url(self.league), "post", {"name": "x" * 101}),
            (seasons_url(self.league), "post", {"description": "x" * 10001}),
        ]
        for url, method, body in cases:
            with self.subTest(body=list(body)):
                response = getattr(self.admin(), method)(url, body, format="json")
                self.assert_code(response, 400, "too_long")
        self.assertFalse(Season.objects.filter(league=self.league).exists())
        season = make_season(self.league)
        self.assert_code(self.patch(season, name="y" * 101), 400, "too_long")
        response = self.admin().post(
            divisions_url(season), {"name": "d" * 65}, format="json"
        )
        self.assert_code(response, 400, "too_long")
        season.refresh_from_db()
        self.assertEqual(season.name, "Season 1")
        self.assertEqual(season.divisions.count(), 1)

    def test_naive_season_dates_rejected(self) -> None:
        for field in ("registration_opens_at", "season_starts_at"):
            with self.subTest(field=field):
                response = self.admin().post(
                    seasons_url(self.league),
                    {field: "2027-01-10T19:00:00"},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(set(response.json()), {"detail", "code"})
        self.assertFalse(Season.objects.filter(league=self.league).exists())
        season = make_season(self.league)
        response = self.patch(season, season_starts_at="2027-01-10T19:00:00")
        self.assertEqual(response.status_code, 400)

    def test_list_excludes_draft_for_public(self) -> None:
        draft = make_season(self.league)
        open_ = make_season(self.league, status="registration_open")
        for role in ("anon", "member", "staff", "departed_admin"):
            with self.subTest(role=role):
                data = self.client_for(role).get(seasons_url(self.league)).json()
                self.assertEqual([r["pk"] for r in data["results"]], [open_.pk])
        for role in ("league_admin", "org_admin", "site_admin"):
            with self.subTest(role=role):
                data = self.client_for(role).get(seasons_url(self.league)).json()
                self.assertEqual(
                    [r["pk"] for r in data["results"]], [open_.pk, draft.pk]
                )

    def test_detail_draft_404_for_non_admin(self) -> None:
        draft = make_season(self.league)
        for role in ("anon", "user", "member", "staff", "departed_admin"):
            with self.subTest(role=role):
                client = self.client_for(role)
                self.assertEqual(client.get(season_url(draft)).status_code, 404)
                self.assertEqual(client.get(divisions_url(draft)).status_code, 404)
        self.assertEqual(self.admin().get(season_url(draft)).status_code, 200)
        self.assertEqual(self.admin().get(divisions_url(draft)).status_code, 200)

    def test_delete_only_draft_or_cancelled(self) -> None:
        for status in (
            "registration_open",
            "registration_closed",
            "regular_season",
            "completed",
        ):
            with self.subTest(status=status):
                season = make_season(self.league, status=status)
                response = self.admin().delete(season_url(season))
                self.assert_code(response, 400, "season_not_deletable")
                self.assertTrue(Season.objects.filter(pk=season.pk).exists())
        for status in ("draft", "cancelled"):
            with self.subTest(status=status):
                season = make_season(self.league, status=status)
                self.assertEqual(
                    self.admin().delete(season_url(season)).status_code, 204
                )
                self.assertFalse(Season.objects.filter(pk=season.pk).exists())

    def test_division_crud_and_delete_rules(self) -> None:
        season = make_season(self.league, status="registration_open")
        client = self.admin()
        created = client.post(divisions_url(season), {"name": "Upper"}, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(created.json()["order"], 1)
        self.assertFalse(created.json()["is_default"])
        self.assert_code(
            client.post(divisions_url(season), {"name": "Upper"}, format="json"),
            400,
            "division_name_taken",
        )
        upper = Division.objects.get(pk=created.json()["pk"])
        patched = client.patch(
            division_url(upper),
            {"name": "Premier", "team_mmr_total_cap": 24000, "player_mmr_cap": 6000},
            format="json",
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertEqual(patched.json()["name"], "Premier")
        self.assertEqual(patched.json()["team_mmr_total_cap"], 24000)
        self.assertEqual(patched.json()["player_mmr_cap"], 6000)
        self.assert_code(
            client.patch(division_url(upper), {"name": "Main"}, format="json"),
            400,
            "division_name_taken",
        )

        default = season.divisions.get(is_default=True)
        self.assert_code(client.delete(division_url(default)), 400, "default_division")

        captain = make_org_member(self.org)
        for status in ("pending", "approved"):
            with self.subTest(status=status):
                team = make_team(season, captain, status=status, division=upper)
                self.assert_code(
                    client.delete(division_url(upper)), 400, "division_not_empty"
                )
                team.members.all().delete()
                team.delete()
        self.assertEqual(client.delete(division_url(upper)).status_code, 204)
        self.assertFalse(Division.objects.filter(pk=upper.pk).exists())

        Season.objects.filter(pk=season.pk).update(status="registration_closed")
        lower = Division.objects.create(season=season, name="Lower", order=4)
        for body in ({"team_mmr_total_cap": 15000}, {"player_mmr_cap": 3000}):
            with self.subTest(body=body):
                self.assert_code(
                    client.patch(division_url(lower), body, format="json"),
                    400,
                    "season_frozen",
                )
        Season.objects.filter(pk=season.pk).update(status="regular_season")
        self.assert_code(
            client.post(divisions_url(season), {"name": "Late"}, format="json"),
            400,
            "season_frozen",
        )

    def test_division_delete_reassigns_rejected_and_withdrawn_to_default(
        self,
    ) -> None:
        season = make_season(self.league, status="registration_open")
        client = self.admin()
        default = season.divisions.get(is_default=True)
        upper = Division.objects.create(season=season, name="Upper", order=1)
        rejected = make_team(
            season, make_org_member(self.org), status="rejected", division=upper
        )
        withdrawn = make_team(
            season, make_org_member(self.org), status="withdrawn", division=upper
        )
        pending = make_team(
            season, make_org_member(self.org), status="pending", division=upper
        )
        self.assert_code(client.delete(division_url(upper)), 400, "division_not_empty")
        rejected.refresh_from_db()
        self.assertEqual(rejected.division_id, upper.pk)
        pending.members.all().delete()
        pending.delete()
        self.assertEqual(client.delete(division_url(upper)).status_code, 204)
        for team in (rejected, withdrawn):
            team.refresh_from_db()
            self.assertEqual(team.division_id, default.pk)
        self.assertFalse(Division.objects.filter(pk=upper.pk).exists())

    def test_list_item_team_count(self) -> None:
        season = make_season(self.league, status="registration_open")
        now = timezone.now()
        make_team(season, make_org_member(self.org), status="approved")
        make_team(season, make_org_member(self.org), status="approved")
        make_team(season, make_org_member(self.org), status="pending")
        make_team(season, make_org_member(self.org), status="rejected")
        withdrawn_after = make_team(
            season, make_org_member(self.org), status="withdrawn"
        )
        withdrawn_after.approved_at = now
        withdrawn_after.save(update_fields=["approved_at"])
        make_team(season, make_org_member(self.org), status="withdrawn")
        data = self.client_for("anon").get(seasons_url(self.league)).json()
        self.assertEqual(data["results"][0]["team_count"], 3)
        detail = self.client_for("anon").get(season_url(season)).json()
        self.assertEqual(detail["team_count"], 3)

    def test_list_newest_first(self) -> None:
        seasons = [
            make_season(self.league, status="registration_open") for _ in range(3)
        ]
        data = self.client_for("anon").get(seasons_url(self.league)).json()
        self.assertEqual(
            [r["number"] for r in data["results"]],
            [s.number for s in reversed(seasons)],
        )
        self.assertTrue(all(r["viewer_can_register"] is False for r in data["results"]))

    def test_viewer_can_manage_can_staff(self) -> None:
        season = make_season(self.league, status="registration_open")
        for role, (manage, staff) in VIEWER_FLAGS.items():
            with self.subTest(role=role):
                viewer = self.client_for(role).get(season_url(season)).json()["viewer"]
                self.assertEqual(
                    (viewer["can_manage"], viewer["can_staff"]), (manage, staff)
                )
                user = self.roles[role]
                self.assertEqual(viewer["pk"], user.pk if user else None)
                self.assertIsNone(viewer["team_id"])
                self.assertFalse(viewer["is_captain"])
                self.assertEqual(viewer["can_register"], role in ORG_MEMBER_ROLES)

    def test_list_envelope_viewer_can_manage(self) -> None:
        for role, (manage, _) in VIEWER_FLAGS.items():
            with self.subTest(role=role):
                data = self.client_for(role).get(seasons_url(self.league)).json()
                self.assertEqual(data["viewer"], {"can_manage": manage})

    def test_viewer_roster_locked(self) -> None:
        now = timezone.now()
        season = make_season(
            self.league,
            status="registration_open",
            roster_lock_at=now + timedelta(days=1),
        )
        client = self.client_for("anon")
        self.assertFalse(
            client.get(season_url(season)).json()["viewer"]["roster_locked"]
        )
        Season.objects.filter(pk=season.pk).update(
            roster_lock_at=now - timedelta(minutes=1)
        )
        self.assertTrue(
            client.get(season_url(season)).json()["viewer"]["roster_locked"]
        )
        Season.objects.filter(pk=season.pk).update(
            roster_lock_at=None, status="regular_season"
        )
        self.assertTrue(
            client.get(season_url(season)).json()["viewer"]["roster_locked"]
        )

    def test_division_delete_refused_when_matches_reference_it(self) -> None:
        season, _ = make_closed_season(self.org, self.league, 2)
        upper = Division.objects.create(season=season, name="Upper", order=1)
        upper_teams = [
            make_team(season, make_org_member(self.org), division=upper)
            for _ in range(2)
        ]
        start_season(season)
        for team in upper_teams:
            withdraw_team(team, None)
        self.assert_code(
            self.admin().delete(division_url(upper)), 400, "division_not_empty"
        )
        self.assertTrue(Division.objects.filter(pk=upper.pk).exists())
        for team in upper_teams:
            team.refresh_from_db()
            self.assertEqual(team.division_id, upper.pk)
