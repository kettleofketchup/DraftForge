from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.core.cache import cache as django_cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from league.models import League, LeagueUser
from org.models import OrgUser
from seasons.models import (
    LeagueSeasonSettings,
    Season,
    SeasonLog,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.services.mmr_caps import RosterEntry, roster_mmr
from seasons.services.registration import member_mmrs
from seasons.tests.fixtures import (
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)
from seasons.tests.test_permissions_matrix import (
    MatrixCase,
    attach_role_teams,
    eligible_url,
    season_url,
    seasons_url,
    teams_url,
)
from seasons.throttles import SeasonsMemberLookupThrottle
from tests.cache import flush_run_cache


def client_for(user: CustomUser | None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user)
    return client


def depart(user: CustomUser) -> None:
    OrgUser.objects.filter(user=user).update(is_active=False)


class RegistrationBase(TestCase):
    private = False

    def setUp(self) -> None:
        flush_run_cache()
        self.org, self.league = make_org_league(private=self.private)
        self.season = make_season(self.league, status="registration_open")

    def tearDown(self) -> None:
        flush_run_cache()

    def register(
        self,
        user: CustomUser | None,
        members: list[dict[str, Any]],
        name: str = "Ancients",
    ) -> Any:
        return client_for(user).post(
            teams_url(self.season), {"name": name, "members": members}, format="json"
        )

    def assert_code(self, response: Any, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status, response.content)
        extra = {"mmr_cap"} if code == "mmr_cap_exceeded" else set()
        self.assertEqual(set(response.json()), {"detail", "code"} | extra)
        self.assertEqual(response.json()["code"], code)

    def set_caps(self, total: int | None = None, player: int | None = None) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            team_mmr_total_cap=total, player_mmr_cap=player
        )


class RegistrationApiTest(RegistrationBase):
    def test_register_creates_pending_team_with_captain_member(self) -> None:
        captain = make_org_member(self.org)
        a, b = make_org_member(self.org), make_org_member(self.org)
        response = self.register(
            captain, [{"user_id": a.pk}, {"user_id": b.pk, "role": "substitute"}]
        )
        self.assertEqual(response.status_code, 201, response.content)
        team = SeasonTeam.objects.get(pk=response.json()["pk"])
        self.assertEqual(
            (team.status, team.captain_id, team.division_id),
            ("pending", captain.pk, None),
        )
        roles = dict(team.members.filter(active=True).values_list("user_id", "role"))
        self.assertEqual(
            roles, {captain.pk: "player", a.pk: "player", b.pk: "substitute"}
        )
        self.assertTrue(
            SeasonLog.objects.filter(
                target_team=team, action="team_registered"
            ).exists()
        )

    def test_register_requires_registration_open_and_unlocked(self) -> None:
        member = make_org_member(self.org)
        Season.objects.filter(pk=self.season.pk).update(status="registration_closed")
        self.assert_code(self.register(member, []), 400, "registration_closed")
        Season.objects.filter(pk=self.season.pk).update(
            status="registration_open",
            roster_lock_at=timezone.now() - timedelta(hours=1),
        )
        self.assert_code(self.register(member, []), 400, "registration_closed")
        admin = make_org_member(self.org)
        self.league.admins.add(admin)
        self.assertEqual(self.register(admin, []).status_code, 201)
        Season.objects.filter(pk=self.season.pk).update(status="draft")
        self.assertEqual(self.register(member, []).status_code, 404)
        self.assertEqual(SeasonTeam.objects.count(), 1)

    def test_register_after_closes_at_refused_admin_bypasses(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            registration_closes_at=timezone.now() - timedelta(minutes=1)
        )
        member = make_org_member(self.org)
        self.assert_code(self.register(member, []), 400, "registration_closed")
        admin = make_org_member(self.org)
        self.league.admins.add(admin)
        self.assertEqual(self.register(admin, []).status_code, 201)

    def test_member_not_eligible_generic(self) -> None:
        captain = make_org_member(self.org)
        stranger = CustomUser.objects.create_user(username="stranger", password="x")
        with capture_logs() as logs:
            unknown = self.register(captain, [{"user_id": 999999}])
            outside = self.register(captain, [{"user_id": stranger.pk}])
        self.assert_code(unknown, 400, "member_not_eligible")
        self.assertEqual(unknown.json(), outside.json())
        self.assertEqual(sum(1 for e in logs if e["event"] == "member_not_eligible"), 2)
        self.assertFalse(SeasonTeam.objects.exists())

    def test_eligibility_checked_before_already_on_team(self) -> None:
        gone = make_org_member(self.org)
        make_team(self.season, make_org_member(self.org), [gone], status="pending")
        depart(gone)
        captain = make_org_member(self.org)
        self.assert_code(
            self.register(captain, [{"user_id": gone.pk}]), 400, "member_not_eligible"
        )

    def test_already_on_team(self) -> None:
        taken = make_org_member(self.org)
        make_team(self.season, make_org_member(self.org), [taken], status="pending")
        captain = make_org_member(self.org)
        self.assert_code(
            self.register(captain, [{"user_id": taken.pk}]), 400, "already_on_team"
        )
        self.assertEqual(SeasonTeam.objects.count(), 1)

    def test_departed_member_rejected(self) -> None:
        gone = make_org_member(self.org)
        depart(gone)
        self.assert_code(
            self.register(make_org_member(self.org), [{"user_id": gone.pk}]),
            400,
            "member_not_eligible",
        )

    def test_registration_creates_no_league_user(self) -> None:
        captain = make_org_member(self.org)
        mate = make_org_member(self.org)
        before = LeagueUser.objects.count()
        self.assertEqual(
            self.register(captain, [{"user_id": mate.pk}]).status_code, 201
        )
        self.assertEqual(LeagueUser.objects.count(), before)

    def test_duplicate_team_name_refused(self) -> None:
        self.assertEqual(self.register(make_org_member(self.org), []).status_code, 201)
        self.assert_code(
            self.register(make_org_member(self.org), [], name="ANCIENTS"),
            400,
            "team_name_taken",
        )

    def test_org_less_league_registration_refused(self) -> None:
        league = League.objects.create(name="Orgless", timezone="UTC")
        LeagueSeasonSettings.objects.create(league=league, enabled=True)
        season = make_season(league, status="registration_open")
        user = CustomUser.objects.create_user(username="orgless_user", password="x")
        site_admin = CustomUser.objects.create_user(
            username="orgless_site_admin", password="x", is_staff=True
        )
        response = client_for(user).post(
            teams_url(season), {"name": "X", "members": []}, format="json"
        )
        self.assert_code(response, 403, "not_league_eligible")
        for caller in (user, site_admin):
            with self.subTest(caller=caller.username):
                self.assert_code(
                    client_for(caller).get(eligible_url(season, "a")),
                    403,
                    "not_league_eligible",
                )

    def test_eligible_users_search_mode_for_org_member_viewers(self) -> None:
        viewer = make_org_member(self.org)
        target = make_org_member(self.org)
        CustomUser.objects.create_user(username=f"{target.username}x", password="x")
        response = client_for(viewer).get(eligible_url(self.season, target.username))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["mode"], "search")
        self.assertEqual([u["pk"] for u in response.json()["results"]], [target.pk])

    def eligible_mmrs(self, user: CustomUser, query: str) -> dict[int, int | None]:
        response = client_for(user).get(eligible_url(self.season, query))
        self.assertEqual(response.status_code, 200, response.content)
        return {u["pk"]: u["league_mmr"] for u in response.json()["results"]}

    def test_eligible_league_mmr_staff_seeded(self) -> None:
        staff = make_org_member(self.org)
        self.league.staff.add(staff)
        league_mate = make_org_member(
            self.org, self.league, mmr=3100, league_member=True
        )
        outsider = make_org_member(self.org, mmr=4400)
        unknown = make_org_member(self.org)
        found = self.eligible_mmrs(staff, "season_user_")
        self.assertEqual(found[league_mate.pk], 3100)
        self.assertEqual(found[outsider.pk], 4400)
        self.assertIsNone(found[unknown.pk])

    def test_eligible_league_mmr_league_viewer_only_for_league_members(self) -> None:
        viewer = make_org_member(self.org)
        league_mate = make_org_member(
            self.org, self.league, mmr=3100, league_member=True
        )
        outsider = make_org_member(self.org, mmr=4400)
        found = self.eligible_mmrs(viewer, "season_user_")
        self.assertEqual(found[league_mate.pk], 3100)
        self.assertIsNone(found[outsider.pk])

    def test_eligible_users_404_when_disabled(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        response = client_for(make_org_member(self.org)).get(eligible_url(self.season))
        self.assertEqual(response.status_code, 404)

    def test_eligible_users_403_captain_after_lock(self) -> None:
        captain = make_org_member(self.org)
        make_team(self.season, captain, status="approved")
        Season.objects.filter(pk=self.season.pk).update(status="registration_closed")
        self.assertEqual(
            client_for(captain).get(eligible_url(self.season, "a")).status_code, 200
        )
        Season.objects.filter(pk=self.season.pk).update(
            roster_lock_at=timezone.now() - timedelta(minutes=1)
        )
        self.assert_code(
            client_for(captain).get(eligible_url(self.season, "a")),
            403,
            "not_league_eligible",
        )


class RegistrationMmrCapTest(RegistrationBase):
    def over_cap(self) -> tuple[CustomUser, list[dict[str, Any]]]:
        self.set_caps(total=6000)
        captain = make_org_member(self.org, mmr=3000)
        mate = make_org_member(self.org, mmr=3500)
        return captain, [{"user_id": mate.pk}]

    def test_register_refused_writes_teamless_refusal_row(self) -> None:
        cases: list[tuple[str, dict[str, int], int]] = [
            ("team_total", {"total": 6000}, 3500),
            ("player_max", {"player": 6500}, 6900),
        ]
        for kind, caps, mate_mmr in cases:
            with self.subTest(kind=kind):
                self.set_caps(**caps)
                captain = make_org_member(self.org, mmr=3000)
                mate = make_org_member(self.org, mmr=mate_mmr)
                teams = SeasonTeam.objects.count()
                members = SeasonTeamMember.objects.count()
                name = f"Probe {kind}"
                response = self.register(captain, [{"user_id": mate.pk}], name=name)
                self.assert_code(response, 400, "mmr_cap_exceeded")
                self.assertEqual(response.json()["mmr_cap"]["cap_kind"], kind)
                self.assertEqual(SeasonTeam.objects.count(), teams)
                self.assertEqual(SeasonTeamMember.objects.count(), members)
                row = SeasonLog.objects.get(
                    season=self.season, action="mmr_cap_refused", actor=captain
                )
                self.assertIsNone(row.target_team_id)
                self.assertEqual(
                    row.target_user_id, mate.pk if kind == "player_max" else None
                )
                self.assertEqual(
                    set(row.details), {"cap_kind", "team_name", "user_ids"}
                )
                self.assertEqual(row.details["cap_kind"], kind)
                self.assertEqual(row.details["team_name"], name)
                self.assertEqual(set(row.details["user_ids"]), {captain.pk, mate.pk})

    def test_register_at_total_cap_allowed(self) -> None:
        self.set_caps(total=25000, player=6500)
        captain = make_org_member(self.org, mmr=5000)
        mates = [make_org_member(self.org, mmr=5000) for _ in range(4)]
        response = self.register(captain, [{"user_id": m.pk} for m in mates])
        self.assertEqual(response.status_code, 201, response.content)

    def test_register_substitute_excluded_from_total(self) -> None:
        self.set_caps(total=6000)
        captain = make_org_member(self.org, mmr=3000)
        mate = make_org_member(self.org, mmr=3000)
        sub = make_org_member(self.org, mmr=5000)
        response = self.register(
            captain,
            [{"user_id": mate.pk}, {"user_id": sub.pk, "role": "substitute"}],
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_no_mmr_member_counts_zero(self) -> None:
        self.set_caps(total=6000, player=6500)
        captain = make_org_member(self.org, mmr=3000)
        mate = make_org_member(self.org, mmr=3000)
        nobody = make_org_member(self.org)
        response = self.register(
            captain, [{"user_id": mate.pk}, {"user_id": nobody.pk}]
        )
        self.assertEqual(response.status_code, 201, response.content)
        ids = [captain.pk, mate.pk, nobody.pk]
        mmrs, _ = member_mmrs(self.league, ids, seeded=True)
        summary = roster_mmr([RosterEntry(uid, "player") for uid in ids], mmrs)
        self.assertEqual(summary.total, 6000)
        self.assertEqual(summary.unknown_user_ids, {nobody.pk})

    def test_search_mode_refusal_records_one_lookup(self) -> None:
        captain, members = self.over_cap()
        with patch.object(
            SeasonsMemberLookupThrottle, "allow_request", autospec=True
        ) as allow:
            allow.return_value = True
            response = self.register(captain, members)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(allow.call_count, 1)

    def test_refusal_with_spent_budget_still_400(self) -> None:
        captain, members = self.over_cap()
        with patch.object(
            SeasonsMemberLookupThrottle, "allow_request", autospec=True
        ) as allow:
            allow.return_value = False
            response = self.register(captain, members)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(allow.call_count, 1)

    def test_staff_refusal_records_no_lookup(self) -> None:
        captain, members = self.over_cap()
        self.league.admins.add(captain)
        with patch.object(
            SeasonsMemberLookupThrottle, "allow_request", autospec=True
        ) as allow:
            allow.return_value = True
            response = self.register(captain, members)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(allow.call_count, 0)


class PrivateOrgRegistrationTest(RegistrationBase):
    private = True

    def test_ineligible_caller_403_before_member_resolution(self) -> None:
        real = make_org_member(self.org)
        outsider = CustomUser.objects.create_user(username="outsider", password="x")
        gone = make_org_member(self.org)
        depart(gone)
        for caller in (outsider, gone):
            with self.subTest(caller=caller.username), capture_logs() as logs:
                with_real = self.register(caller, [{"discord_username": real.username}])
                with_bogus = self.register(caller, [{"discord_username": "nobody"}])
                self.assert_code(with_real, 403, "not_league_eligible")
                self.assertEqual(with_real.json(), with_bogus.json())
                self.assertFalse(any(e["event"] == "member_not_eligible" for e in logs))
                self.assertIsNone(
                    django_cache.get(f"throttle_seasons_member_lookup_{caller.pk}")
                )
        self.assertFalse(SeasonTeam.objects.exists())

    def test_private_org_plain_member_raw_user_id_refused(self) -> None:
        captain = make_org_member(self.org)
        mate = make_org_member(self.org)
        self.assert_code(
            self.register(captain, [{"user_id": mate.pk}]), 400, "member_not_eligible"
        )
        response = self.register(captain, [{"discord_username": mate.username.upper()}])
        self.assertEqual(response.status_code, 201, response.content)

    @patch.object(SeasonsMemberLookupThrottle, "rate", "2/min", create=True)
    def test_private_org_member_refs_throttled(self) -> None:
        captain = make_org_member(self.org)
        mates = [make_org_member(self.org) for _ in range(3)]
        response = self.register(
            captain, [{"discord_username": m.username} for m in mates]
        )
        self.assert_code(response, 429, "throttled")
        self.assertFalse(SeasonTeam.objects.exists())

    @patch.object(SeasonsMemberLookupThrottle, "rate", "2/min", create=True)
    def test_eligible_users_exact_mode_throttled(self) -> None:
        viewer = make_org_member(self.org)
        client = client_for(viewer)
        for _ in range(2):
            self.assertEqual(
                client.get(eligible_url(self.season, "abc")).status_code, 200
            )
        self.assert_code(client.get(eligible_url(self.season, "abc")), 429, "throttled")
        flush_run_cache()
        other = make_org_member(self.org)
        self.assertEqual(
            client_for(other).get(eligible_url(self.season, "abc")).status_code, 200
        )
        mates = [make_org_member(self.org) for _ in range(2)]
        response = client_for(other).post(
            teams_url(self.season),
            {
                "name": "Shared",
                "members": [{"discord_username": m.username} for m in mates],
            },
            format="json",
        )
        self.assert_code(response, 429, "throttled")

    def test_exact_mode_refusal_records_no_extra_lookup(self) -> None:
        self.set_caps(total=6000)
        captain = make_org_member(self.org, mmr=3000)
        mates = [make_org_member(self.org, mmr=2000) for _ in range(2)]
        with patch.object(
            SeasonsMemberLookupThrottle, "allow_request", autospec=True
        ) as allow:
            allow.return_value = True
            response = self.register(
                captain, [{"discord_username": m.username} for m in mates]
            )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertIsNone(response.json()["mmr_cap"]["actual"])
        self.assertEqual(allow.call_count, 2)

    def test_eligible_users_exact_mode_private_org(self) -> None:
        viewer = make_org_member(self.org)
        target = make_org_member(self.org)
        stranger = CustomUser.objects.create_user(
            username="private_stranger", password="x"
        )
        client = client_for(viewer)
        partial = client.get(eligible_url(self.season, target.username[:-1]))
        self.assertEqual(partial.json(), {"mode": "exact", "results": []})
        exact = client.get(eligible_url(self.season, target.username.upper()))
        self.assertEqual([u["pk"] for u in exact.json()["results"]], [target.pk])
        none = client.get(eligible_url(self.season, stranger.username))
        self.assertEqual(none.json()["results"], [])

    def test_eligible_league_mmr_null_for_exact_mode_outsider(self) -> None:
        viewer = make_org_member(self.org)
        target = make_org_member(self.org, self.league, mmr=3100, league_member=True)
        response = client_for(viewer).get(eligible_url(self.season, target.username))
        self.assertEqual(response.json()["mode"], "exact")
        self.assertEqual(
            [(u["pk"], u["league_mmr"]) for u in response.json()["results"]],
            [(target.pk, None)],
        )

    def test_eligible_league_mmr_exact_mode_league_member_viewer(self) -> None:
        viewer = make_org_member(self.org, self.league, league_member=True)
        target = make_org_member(self.org, self.league, mmr=3100, league_member=True)
        outsider = make_org_member(self.org, mmr=4400)
        client = client_for(viewer)
        found = client.get(eligible_url(self.season, target.username)).json()
        self.assertEqual(found["mode"], "exact")
        self.assertEqual(found["results"][0]["league_mmr"], 3100)
        hidden = client.get(eligible_url(self.season, outsider.username)).json()
        self.assertIsNone(hidden["results"][0]["league_mmr"])

    def test_eligible_users_403_outsider_no_lookup_logged(self) -> None:
        outsider = CustomUser.objects.create_user(username="peeker", password="x")
        real = make_org_member(self.org)
        with capture_logs() as logs:
            response = client_for(outsider).get(
                eligible_url(self.season, real.username)
            )
        self.assert_code(response, 403, "not_league_eligible")
        self.assertFalse(
            any(e["event"] == "season_eligible_users_lookup" for e in logs)
        )


class ViewerBlockTest(MatrixCase):
    ROLES_UNDER_TEST: tuple[str, ...] = (
        "anon",
        "user",
        "member",
        "captain",
        "departed_captain",
        "staff",
        "league_admin",
    )

    def viewer(self, role: str, season: Season) -> dict[str, Any]:
        response = self.client_for(role).get(season_url(season))
        self.assertEqual(response.status_code, 200)
        return response.json()["viewer"]

    def scenario(self, name: str) -> Season:
        now = timezone.now()
        if name == "open":
            return make_season(self.league, status="registration_open", roster_min=1)
        if name == "locked":
            return make_season(
                self.league,
                status="registration_open",
                roster_lock_at=now - timedelta(minutes=1),
            )
        return make_season(
            self.league,
            status="registration_open",
            registration_closes_at=now - timedelta(minutes=1),
        )

    def test_viewer_block_per_role(self) -> None:
        season = self.scenario("open")
        teams = attach_role_teams(self.roles, season)
        expected = {
            "anon": (None, False, False),
            "user": (None, False, False),
            "member": (None, False, True),
            "captain": (teams["captain"].pk, True, False),
            "departed_captain": (teams["departed_captain"].pk, False, False),
            "staff": (None, False, True),
            "league_admin": (None, False, True),
        }
        for role, flags in expected.items():
            with self.subTest(role=role):
                block = self.viewer(role, season)
                self.assertEqual(
                    (block["team_id"], block["is_captain"], block["can_register"]),
                    flags,
                )
                self.assertFalse(block["roster_locked"])
        member = self.roles["member"]
        assert member is not None
        joined = make_team(
            season, make_org_member(self.org), [member], status="pending"
        )
        block = self.viewer("member", season)
        self.assertEqual((block["team_id"], block["can_register"]), (joined.pk, False))

        Season.objects.filter(pk=season.pk).update(
            roster_lock_at=timezone.now() - timedelta(minutes=1)
        )
        for role in self.ROLES_UNDER_TEST:
            with self.subTest(role=role, phase="locked"):
                block = self.viewer(role, season)
                self.assertTrue(block["roster_locked"])
                self.assertEqual(block["can_register"], role == "league_admin")

    def test_can_register_matches_register_endpoint(self) -> None:
        for name in ("open", "locked", "closes_passed"):
            for role in self.ROLES_UNDER_TEST:
                with self.subTest(scenario=name, role=role):
                    season = self.scenario(name)
                    if role in ("captain", "departed_captain"):
                        attach_role_teams(self.roles, season)
                    flag = self.viewer(role, season)["can_register"]
                    response = self.client_for(role).post(
                        teams_url(season),
                        {"name": f"{name}-{role}", "members": []},
                        format="json",
                    )
                    self.assertEqual(
                        response.status_code == 201, flag, response.content
                    )

    def test_list_viewer_can_register_matches_detail(self) -> None:
        seasons = [self.scenario(name) for name in ("open", "locked", "closes_passed")]
        attach_role_teams(self.roles, seasons[0])
        for role in self.ROLES_UNDER_TEST:
            with self.subTest(role=role):
                listed = {
                    item["pk"]: item["viewer_can_register"]
                    for item in self.client_for(role)
                    .get(seasons_url(self.league))
                    .json()["results"]
                }
                for season in seasons:
                    self.assertEqual(
                        listed[season.pk], self.viewer(role, season)["can_register"]
                    )
