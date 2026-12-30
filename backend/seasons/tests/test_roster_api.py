import re
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League, LeagueUser
from org.models import OrgUser
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    Season,
    SeasonLog,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.services.mmr_caps import CapViolation, EffectiveCaps, effective_caps
from seasons.services.registration import _reveal_actual
from seasons.tests.fixtures import (
    make_match,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
    start_season,
)
from seasons.tests.test_permissions_matrix import (
    decision_url,
    member_url,
    members_url,
    team_division_url,
    team_url,
    teams_url,
    withdraw_url,
)
from seasons.throttles import SeasonsMemberLookupThrottle
from tests.cache import flush_run_cache


def client_for(user: CustomUser | None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user)
    return client


class RosterBase(TestCase):
    private = False

    def setUp(self) -> None:
        flush_run_cache()
        self.org, self.league = make_org_league(private=self.private)
        now = timezone.now()
        self.season = make_season(
            self.league,
            status="registration_open",
            roster_min=1,
            registration_closes_at=now + timedelta(days=5),
            roster_lock_at=now + timedelta(days=6),
        )
        self.admin = make_org_member(self.org)
        self.league.admins.add(self.admin)
        self.staff = make_org_member(self.org)
        self.league.staff.add(self.staff)
        self.captain = make_org_member(
            self.org, self.league, mmr=3000, league_member=True
        )

    def tearDown(self) -> None:
        flush_run_cache()

    def member(self, **kw: Any) -> CustomUser:
        return make_org_member(self.org, self.league, **kw)

    def team(
        self, members: list[CustomUser] | None = None, status: str = "approved"
    ) -> SeasonTeam:
        team = make_team(self.season, self.captain, members or [], status=status)
        if status == "approved":
            SeasonTeam.objects.filter(pk=team.pk).update(approved_at=timezone.now())
            team.refresh_from_db()
        return team

    def lock(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            roster_lock_at=timezone.now() - timedelta(minutes=1)
        )

    def assert_code(self, response: Any, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status, response.content)
        extra = {"mmr_cap"} if code == "mmr_cap_exceeded" else set()
        self.assertEqual(set(response.json()), {"detail", "code"} | extra)
        self.assertEqual(response.json()["code"], code)

    def row(self, team: SeasonTeam, user: CustomUser) -> SeasonTeamMember:
        return SeasonTeamMember.objects.get(team=team, user=user)


class RosterApiTest(RosterBase):
    def test_captain_edits_until_lock_then_403_roster_locked(self) -> None:
        team = self.team(status="pending")
        cap = client_for(self.captain)
        a, b = self.member(), self.member()
        self.assertEqual(
            cap.post(members_url(team), {"user_id": a.pk}, format="json").status_code,
            201,
        )
        self.assertEqual(
            cap.post(members_url(team), {"user_id": b.pk}, format="json").status_code,
            201,
        )
        self.assertEqual(
            cap.patch(
                member_url(team, a), {"role": "substitute"}, format="json"
            ).status_code,
            200,
        )
        self.assertEqual(cap.delete(member_url(team, a)).status_code, 204)
        self.lock()
        c = self.member()
        self.assert_code(
            cap.post(members_url(team), {"user_id": c.pk}, format="json"),
            403,
            "roster_locked",
        )
        self.assert_code(
            cap.patch(member_url(team, b), {"role": "substitute"}, format="json"),
            403,
            "roster_locked",
        )
        self.assert_code(cap.delete(member_url(team, b)), 403, "roster_locked")
        self.assert_code(
            cap.patch(team_url(team), {"name": "Late"}, format="json"),
            403,
            "roster_locked",
        )
        self.assertTrue(self.row(team, b).active)

    def test_admin_edits_after_lock_creates_league_user_and_checks_cap(self) -> None:
        team = self.team()
        self.lock()
        newcomer = self.member(mmr=3200)
        self.assertFalse(
            LeagueUser.objects.filter(user=newcomer, league=self.league).exists()
        )
        response = client_for(self.admin).post(
            members_url(team), {"user_id": newcomer.pk}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            LeagueUser.objects.get(user=newcomer, league=self.league).mmr, 3200
        )
        team.refresh_from_db()
        self.assertEqual(team.status, "approved")
        Season.objects.filter(pk=self.season.pk).update(player_mmr_cap=3500)
        star = self.member(mmr=9000)
        response = client_for(self.admin).post(
            members_url(team), {"user_id": star.pk}, format="json"
        )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertIsNone(re.search(r"\d", response.json()["detail"]))
        self.assertFalse(SeasonTeamMember.objects.filter(user=star).exists())
        self.assertFalse(
            LeagueUser.objects.filter(user=star, league=self.league).exists()
        )

    def test_captain_change_on_approved_returns_to_pending(self) -> None:
        cap = client_for(self.captain)
        changes = {
            "add": lambda team, mate: cap.post(
                members_url(team), {"user_id": self.member().pk}, format="json"
            ),
            "remove": lambda team, mate: cap.delete(member_url(team, mate)),
            "role": lambda team, mate: cap.patch(
                member_url(team, mate), {"role": "substitute"}, format="json"
            ),
            "rename": lambda team, mate: cap.patch(
                team_url(team), {"name": f"New {team.pk}"}, format="json"
            ),
        }
        for kind, change in changes.items():
            with self.subTest(kind=kind):
                mate = self.member()
                team = self.team([mate])
                self.assertIn(change(team, mate).status_code, {200, 201, 204})
                team.refresh_from_db()
                self.assertEqual(team.status, "pending")
                self.assertEqual(
                    team.status_reason,
                    "team renamed" if kind == "rename" else "roster changed",
                )
                self.assertIsNotNone(team.approved_at)
                SeasonTeamMember.objects.filter(team=team, active=True).update(
                    active=False, left_reason="removed"
                )
                SeasonTeam.objects.filter(pk=team.pk).update(status="rejected")

    def test_member_self_removal_before_regular_season_even_after_lock(self) -> None:
        a, b = self.member(), self.member()
        team = self.team([a, b])
        self.lock()
        self.assertEqual(client_for(a).delete(member_url(team, a)).status_code, 204)
        self.assertEqual(self.row(team, a).left_reason, "self_left")
        team.refresh_from_db()
        self.assertEqual(team.status, "pending")
        Season.objects.filter(pk=self.season.pk).update(status="regular_season")
        self.assert_code(
            client_for(b).delete(member_url(team, b)), 403, "roster_locked"
        )
        self.assertTrue(self.row(team, b).active)

    def test_approval_rechecks_member_eligibility(self) -> None:
        mate = self.member()
        team = self.team([mate], status="pending")
        OrgUser.objects.filter(user=mate).update(is_active=False)
        response = client_for(self.admin).post(
            decision_url(team), {"status": "approved"}, format="json"
        )
        self.assert_code(response, 400, "member_not_eligible")
        team.refresh_from_db()
        self.assertEqual(team.status, "pending")

    def test_captain_cannot_remove_self(self) -> None:
        team = self.team([self.member()])
        self.assert_code(
            client_for(self.captain).delete(member_url(team, self.captain)),
            400,
            "captain_cannot_leave",
        )
        self.assert_code(
            client_for(self.admin).delete(member_url(team, self.captain)),
            400,
            "captain_cannot_leave",
        )
        self.assertTrue(self.row(team, self.captain).active)

    def test_captain_transfer_admin_only(self) -> None:
        mate = self.member()
        team = self.team([mate])
        SeasonTeamMember.objects.filter(team=team, user=mate).update(role="substitute")
        body = {"captain_user_id": mate.pk}
        self.assertEqual(
            client_for(self.captain)
            .patch(team_url(team), body, format="json")
            .status_code,
            403,
        )
        response = client_for(self.admin).patch(team_url(team), body, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        team.refresh_from_db()
        self.assertEqual(team.captain_id, mate.pk)
        self.assertEqual(self.row(team, mate).role, "player")
        self.assertTrue(
            SeasonLog.objects.filter(
                target_team=team, action="captain_transferred"
            ).exists()
        )
        outsider = self.member()
        self.assert_code(
            client_for(self.admin).patch(
                team_url(team), {"captain_user_id": outsider.pk}, format="json"
            ),
            400,
            "member_not_eligible",
        )

    def test_decision_only_from_pending(self) -> None:
        approved = self.team()
        self.assert_code(
            client_for(self.admin).post(
                decision_url(approved), {"status": "rejected"}, format="json"
            ),
            400,
            "team_not_pending",
        )
        SeasonTeam.objects.filter(pk=approved.pk).update(status="rejected")
        self.assert_code(
            client_for(self.admin).post(
                decision_url(approved), {"status": "approved"}, format="json"
            ),
            400,
            "team_not_pending",
        )

    def test_approval_creates_league_users_sets_approved_at_and_default_division(
        self,
    ) -> None:
        newbie = self.member(mmr=2500)
        team = self.team([newbie], status="pending")
        response = client_for(self.admin).post(
            decision_url(team), {"status": "approved", "reason": "ok"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        team.refresh_from_db()
        self.assertEqual(team.status, "approved")
        self.assertIsNotNone(team.approved_at)
        self.assertEqual(team.decided_by_id, self.admin.pk)
        self.assertEqual(team.division, self.season.divisions.get(is_default=True))
        self.assertEqual(
            LeagueUser.objects.get(user=newbie, league=self.league).mmr, 2500
        )
        upper = Division.objects.create(season=self.season, name="Upper", order=1)
        other = make_team(self.season, self.member(), status="pending")
        client_for(self.admin).post(
            decision_url(other),
            {"status": "approved", "division_id": upper.pk},
            format="json",
        )
        other.refresh_from_db()
        self.assertEqual(other.division_id, upper.pk)

    def test_approval_rechecks_roster_size(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(roster_min=3, roster_max=4)
        team = self.team([self.member()], status="pending")
        self.assert_code(
            client_for(self.admin).post(
                decision_url(team), {"status": "approved"}, format="json"
            ),
            400,
            "roster_size",
        )
        for _ in range(4):
            SeasonTeamMember.objects.create(team=team, user=self.member())
        self.assert_code(
            client_for(self.admin).post(
                decision_url(team), {"status": "approved"}, format="json"
            ),
            400,
            "roster_size",
        )

    def test_mmr_cap_exceeded_and_override(self) -> None:
        sub = self.member(mmr=6000)
        team = self.team([self.member(mmr=3000)], status="pending")
        SeasonTeamMember.objects.create(team=team, user=sub, role="substitute")
        Season.objects.filter(pk=self.season.pk).update(team_mmr_total_cap=5999)
        admin = client_for(self.admin)
        response = admin.post(decision_url(team), {"status": "approved"}, format="json")
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertIsNone(re.search(r"\d", response.json()["detail"]))
        Division.objects.filter(season=self.season, is_default=True).update(
            team_mmr_total_cap=6000
        )
        self.assertEqual(
            admin.post(
                decision_url(team), {"status": "approved"}, format="json"
            ).status_code,
            200,
        )

        body: dict[str, Any] = {"user_id": self.member(mmr=500).pk}
        response = admin.post(members_url(team), body, format="json")
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertIsNone(re.search(r"\d", response.json()["detail"]))
        response = admin.post(
            members_url(team), {**body, "override_mmr_cap": True}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        row = SeasonLog.objects.get(target_team=team, details__override_mmr_cap=True)
        self.assertEqual(row.details["violations"][0]["cap_kind"], "team_total")
        self.assertEqual(row.details["violations"][0]["actual"], 6500)

        Season.objects.filter(pk=self.season.pk).update(team_mmr_total_cap=90000)
        strict = Division.objects.create(
            season=self.season, name="Strict", order=2, team_mmr_total_cap=2000
        )
        other = make_team(self.season, self.member(mmr=2500), status="pending")
        body = {"status": "approved", "division_id": strict.pk}
        self.assert_code(
            admin.post(decision_url(other), body, format="json"),
            400,
            "mmr_cap_exceeded",
        )
        response = admin.post(
            decision_url(other), {**body, "override_mmr_cap": True}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(
            SeasonLog.objects.filter(
                target_team=other, details__override_mmr_cap=True
            ).exists()
        )

    def test_effective_caps_division_overrides_each_field_independently(
        self,
    ) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            team_mmr_total_cap=25000, player_mmr_cap=6500
        )
        upper = Division.objects.create(
            season=self.season, name="Upper", order=1, team_mmr_total_cap=24000
        )
        team = make_team(self.season, self.captain, division=upper)
        team = SeasonTeam.objects.select_related("season", "division").get(pk=team.pk)
        self.assertEqual(effective_caps(team), EffectiveCaps(24000, 6500))
        Division.objects.filter(pk=upper.pk).update(player_mmr_cap=5000)
        upper.refresh_from_db()
        self.assertEqual(effective_caps(team, upper), EffectiveCaps(24000, 5000))

    def test_effective_caps_default_division_when_team_has_none(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            team_mmr_total_cap=25000, player_mmr_cap=6500
        )
        Division.objects.filter(season=self.season, is_default=True).update(
            player_mmr_cap=6000
        )
        team = make_team(self.season, self.captain, status="pending")
        team = SeasonTeam.objects.select_related("season").get(pk=team.pk)
        self.assertIsNone(team.division_id)
        self.assertEqual(effective_caps(team), EffectiveCaps(25000, 6000))

    def test_captain_withdraw_pre_lock_only(self) -> None:
        team = self.team()
        response = client_for(self.captain).post(withdraw_url(team))
        self.assertEqual(response.status_code, 200, response.content)
        team.refresh_from_db()
        self.assertEqual(team.status, "withdrawn")
        later = self.team()
        self.lock()
        self.assert_code(
            client_for(self.captain).post(withdraw_url(later)), 403, "roster_locked"
        )

    def test_admin_withdraw_any_non_terminal(self) -> None:
        self.lock()
        for status in ("registration_closed", "regular_season", "playoffs"):
            with self.subTest(status=status):
                Season.objects.filter(pk=self.season.pk).update(status=status)
                team = self.team()
                self.assertEqual(
                    client_for(self.admin).post(withdraw_url(team)).status_code, 200
                )
        Season.objects.filter(pk=self.season.pk).update(status="completed")
        team = make_team(self.season, self.member(), status="approved")
        self.assert_code(
            client_for(self.admin).post(withdraw_url(team)), 400, "season_frozen"
        )

    def test_team_list_visibility(self) -> None:
        approved = self.team()
        withdrawn_after = make_team(self.season, self.member(), status="approved")
        SeasonTeam.objects.filter(pk=withdrawn_after.pk).update(
            status="withdrawn", approved_at=timezone.now()
        )
        pending_captain = self.member()
        pending = make_team(self.season, pending_captain, status="pending")
        never = make_team(self.season, self.member(), status="pending")
        SeasonTeam.objects.filter(pk=never.pk).update(status="withdrawn")
        rejected = make_team(self.season, self.member(), status="pending")
        SeasonTeam.objects.filter(pk=rejected.pk).update(status="rejected")
        everything = {
            approved.pk,
            withdrawn_after.pk,
            pending.pk,
            never.pk,
            rejected.pk,
        }
        public = {approved.pk, withdrawn_after.pk}

        def listed(user: CustomUser | None) -> set[int]:
            return {
                t["pk"] for t in client_for(user).get(teams_url(self.season)).json()
            }

        self.assertEqual(listed(None), public)
        self.assertEqual(listed(self.member()), public)
        self.assertEqual(listed(pending_captain), public | {pending.pk})
        self.assertEqual(listed(self.staff), everything)
        self.assertEqual(listed(self.admin), everything)
        self.assertEqual(client_for(None).get(team_url(never)).status_code, 404)
        self.assertEqual(client_for(self.staff).get(team_url(never)).status_code, 200)

    def test_reject_deactivates_members_and_frees_them(self) -> None:
        a, b = self.member(), self.member()
        team = self.team([a, b], status="pending")
        response = client_for(self.admin).post(
            decision_url(team), {"status": "rejected", "reason": "no"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        for row in SeasonTeamMember.objects.filter(team=team):
            self.assertFalse(row.active)
            self.assertEqual(row.left_reason, "team_rejected")
            self.assertIsNotNone(row.left_at)
        response = client_for(a).post(
            teams_url(self.season), {"name": "Again", "members": []}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        other = make_team(self.season, self.member(), status="pending")
        response = client_for(self.admin).post(
            members_url(other), {"user_id": b.pk}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_left_reason_per_path(self) -> None:
        removed, leaver, rejected, withdrawn = (self.member() for _ in range(4))
        team = self.team([removed, leaver], status="pending")
        client_for(self.captain).delete(member_url(team, removed))
        client_for(leaver).delete(member_url(team, leaver))
        self.assertEqual(self.row(team, removed).left_reason, "removed")
        self.assertEqual(self.row(team, leaver).left_reason, "self_left")
        r_team = make_team(self.season, rejected, status="pending")
        client_for(self.admin).post(
            decision_url(r_team), {"status": "rejected"}, format="json"
        )
        self.assertEqual(self.row(r_team, rejected).left_reason, "team_rejected")
        w_team = make_team(self.season, withdrawn, status="pending")
        client_for(withdrawn).post(withdraw_url(w_team))
        self.assertEqual(self.row(w_team, withdrawn).left_reason, "team_withdrawn")
        self.assertFalse(
            SeasonTeamMember.objects.filter(active=False, left_reason="").exists()
        )

    def test_oversized_strings_rejected(self) -> None:
        cap = client_for(self.member())
        response = cap.post(
            teams_url(self.season), {"name": "n" * 65, "members": []}, format="json"
        )
        self.assert_code(response, 400, "too_long")
        response = cap.post(
            teams_url(self.season),
            {"name": "ok", "members": [{"discord_username": "d" * 33}]},
            format="json",
        )
        self.assert_code(response, 400, "too_long")
        self.assertFalse(SeasonTeam.objects.exists())
        team = self.team(status="pending")
        self.assert_code(
            client_for(self.captain).patch(
                team_url(team), {"name": "n" * 65}, format="json"
            ),
            400,
            "too_long",
        )
        self.assert_code(
            client_for(self.admin).post(
                decision_url(team),
                {"status": "rejected", "reason": "r" * 501},
                format="json",
            ),
            400,
            "too_long",
        )
        team.refresh_from_db()
        self.assertEqual(team.status, "pending")
        self.assertNotEqual(team.name, "n" * 65)

    def test_decision_and_assign_reject_foreign_division(self) -> None:
        team = self.team(status="pending")
        foreign = make_season(self.league).divisions.get(is_default=True)
        _, other_league = make_org_league()
        far = make_season(other_league).divisions.get(is_default=True)
        for division in (foreign, far):
            with self.subTest(division=division.pk):
                self.assert_code(
                    client_for(self.admin).post(
                        decision_url(team),
                        {"status": "approved", "division_id": division.pk},
                        format="json",
                    ),
                    400,
                    "invalid_division",
                )
                self.assert_code(
                    client_for(self.admin).post(
                        team_division_url(team),
                        {"division_id": division.pk},
                        format="json",
                    ),
                    400,
                    "invalid_division",
                )
        team.refresh_from_db()
        self.assertEqual((team.status, team.division_id), ("pending", None))

    def test_withdrawn_team_shows_roster_at_withdrawal(self) -> None:
        a, b = self.member(), self.member()
        team = self.team([a, b])
        client_for(self.captain).delete(member_url(team, b))
        client_for(self.admin).post(withdraw_url(team))
        data = client_for(None).get(team_url(team)).json()
        self.assertEqual(
            {m["user"]["pk"] for m in data["members"]}, {self.captain.pk, a.pk}
        )

    def test_division_assign_before_schedule(self) -> None:
        team = self.team(status="pending")
        upper = Division.objects.create(season=self.season, name="Upper", order=1)
        response = client_for(self.admin).post(
            team_division_url(team), {"division_id": upper.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["division_id"], upper.pk)
        self.assertTrue(
            SeasonLog.objects.filter(
                target_team=team, action="team_division_changed"
            ).exists()
        )

    def test_division_assign_refused_after_schedule(self) -> None:
        team = self.team()
        rival = make_team(self.season, self.member(), status="approved")
        upper = Division.objects.create(season=self.season, name="Upper", order=1)
        make_match(self.season, team, rival)
        self.assert_code(
            client_for(self.admin).post(
                team_division_url(team), {"division_id": upper.pk}, format="json"
            ),
            400,
            "season_frozen",
        )
        self.season.matches.all().delete()
        Season.objects.filter(pk=self.season.pk).update(status="regular_season")
        self.assert_code(
            client_for(self.admin).post(
                team_division_url(team), {"division_id": upper.pk}, format="json"
            ),
            400,
            "season_frozen",
        )

    def test_admin_add_over_cap_refused_then_override_logged(self) -> None:
        team = self.team()
        Season.objects.filter(pk=self.season.pk).update(player_mmr_cap=3200)
        star = self.member(mmr=8000)
        body: dict[str, Any] = {"user_id": star.pk}
        self.assert_code(
            client_for(self.admin).post(members_url(team), body, format="json"),
            400,
            "mmr_cap_exceeded",
        )
        response = client_for(self.admin).post(
            members_url(team), {**body, "override_mmr_cap": True}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(
            SeasonLog.objects.filter(
                target_team=team, details__override_mmr_cap=True
            ).exists()
        )

    def test_captain_cannot_override_mmr_cap(self) -> None:
        team = self.team()
        response = client_for(self.captain).post(
            members_url(team),
            {"user_id": self.member().pk, "override_mmr_cap": True},
            format="json",
        )
        self.assert_code(response, 403, "mmr_override_forbidden")

    def test_roster_max_enforced_on_add(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(roster_max=2)
        team = self.team([self.member()], status="pending")
        self.assert_code(
            client_for(self.captain).post(
                members_url(team), {"user_id": self.member().pk}, format="json"
            ),
            400,
            "roster_size",
        )

    def test_org_less_league_approval_refused(self) -> None:
        league = League.objects.create(name="Orgless approvals", timezone="UTC")
        LeagueSeasonSettings.objects.create(league=league, enabled=True)
        season = make_season(league, status="registration_open", roster_min=1)
        loner = CustomUser.objects.create_user(username="orgless_captain", password="x")
        team = SeasonTeam.objects.create(
            season=season, name="Loners", captain=loner, status="pending"
        )
        SeasonTeamMember.objects.create(team=team, user=loner)
        site_admin = CustomUser.objects.create_user(
            username="orgless_root", password="x", is_staff=True
        )
        self.assert_code(
            client_for(site_admin).post(
                decision_url(team), {"status": "approved"}, format="json"
            ),
            403,
            "not_league_eligible",
        )
        team.refresh_from_db()
        self.assertEqual(team.status, "pending")


class MmrCapErrorBodyTest(RosterBase):
    def violation(self, *users: CustomUser) -> CapViolation:
        return CapViolation(
            kind="team_total",
            limit=6000,
            actual=6500,
            member_user_id=None,
            input_user_ids=frozenset(u.pk for u in users),
        )

    def test_error_body_ints_survive_exception_handler(self) -> None:
        team = self.team()
        Season.objects.filter(pk=self.season.pk).update(player_mmr_cap=6500)
        star = self.member(mmr=6900)
        response = client_for(self.admin).post(
            members_url(team), {"user_id": star.pk}, format="json"
        )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        body = response.json()
        self.assertEqual(
            body["mmr_cap"],
            {
                "cap_kind": "player_max",
                "limit": 6500,
                "actual": 6900,
                "member_user_id": star.pk,
            },
        )
        for key in ("limit", "actual", "member_user_id"):
            self.assertIs(type(body["mmr_cap"][key]), int)
        self.assertNotRegex(body["detail"], r"\d")

    def test_team_total_error_body_has_no_member(self) -> None:
        team = self.team([self.member(mmr=2000)])
        Season.objects.filter(pk=self.season.pk).update(team_mmr_total_cap=6000)
        response = client_for(self.admin).post(
            members_url(team), {"user_id": self.member(mmr=1500).pk}, format="json"
        )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        cap = response.json()["mmr_cap"]
        self.assertEqual(cap["cap_kind"], "team_total")
        self.assertEqual(cap["limit"], 6000)
        self.assertEqual(cap["actual"], 6500)
        self.assertIsNone(cap["member_user_id"])
        self.assertNotRegex(response.json()["detail"], r"\d")

    def test_reveal_true_for_staff(self) -> None:
        outsider = self.member(mmr=4000)
        violation = self.violation(self.captain, outsider)
        for user in (self.admin, self.staff):
            with self.subTest(user=user.pk):
                self.assertTrue(
                    _reveal_actual(user, self.league, violation, {self.captain.pk})
                )

    def test_reveal_false_without_league_member_view(self) -> None:
        stranger = CustomUser.objects.create_user(username="cap_stranger", password="x")
        violation = self.violation(self.captain)
        self.assertFalse(
            _reveal_actual(stranger, self.league, violation, {self.captain.pk})
        )
        self.assertFalse(
            _reveal_actual(None, self.league, violation, {self.captain.pk})
        )

    def test_reveal_false_when_one_input_not_league_member(self) -> None:
        outsider = self.member(mmr=4000)
        violation = self.violation(self.captain, outsider)
        self.assertFalse(
            _reveal_actual(self.captain, self.league, violation, {self.captain.pk})
        )

    def test_reveal_true_when_all_inputs_are_league_members(self) -> None:
        mate = self.member(mmr=2500, league_member=True)
        violation = self.violation(self.captain, mate)
        self.assertTrue(
            _reveal_actual(
                self.captain, self.league, violation, {self.captain.pk, mate.pk}
            )
        )


class MmrCapEnforcementTest(RosterBase):
    def set_caps(self, total: int | None = None, player: int | None = None) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            team_mmr_total_cap=total, player_mmr_cap=player
        )

    def add(
        self, user: CustomUser, team: SeasonTeam, target: CustomUser, **body: Any
    ) -> Any:
        return client_for(user).post(
            members_url(team), {"user_id": target.pk, **body}, format="json"
        )

    def refusals(self, team: SeasonTeam | None) -> Any:
        return SeasonLog.objects.filter(
            season=self.season, action="mmr_cap_refused", target_team=team
        )

    def test_captain_add_refused_rolls_back_and_logs(self) -> None:
        self.set_caps(total=6000)
        for actor in (self.captain, self.admin):
            with self.subTest(actor=actor.pk):
                lead = (
                    self.captain
                    if actor == self.captain
                    else self.member(mmr=3000, league_member=True)
                )
                team = make_team(self.season, lead, [self.member(mmr=2000)])
                star = self.member(mmr=1500)
                response = self.add(actor, team, star)
                self.assert_code(response, 400, "mmr_cap_exceeded")
                self.assertFalse(SeasonTeamMember.objects.filter(user=star).exists())
                self.assertFalse(
                    LeagueUser.objects.filter(user=star, league=self.league).exists()
                )
                row = self.refusals(team).get()
                self.assertEqual(row.actor_id, actor.pk)
                self.assertIsNone(row.target_user_id)
                self.assertEqual(row.details["cap_kind"], "team_total")
                self.assertEqual(row.details["user_ids"], [star.pk])
                self.assertFalse(
                    SeasonLog.objects.filter(
                        target_team=team, action="member_added"
                    ).exists()
                )
                team.refresh_from_db()
                self.assertEqual(team.status, "approved")

    def test_over_total_team_can_add_low_substitute(self) -> None:
        self.set_caps(total=5000)
        team = self.team([self.member(mmr=3000)], status="pending")
        response = self.add(
            self.captain, team, self.member(mmr=1000), role="substitute"
        )
        self.assertEqual(response.status_code, 201, response.content)
        response = self.add(self.captain, team, self.member(mmr=100))
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["cap_kind"], "team_total")

    def test_add_player_at_total_cap_allowed(self) -> None:
        self.set_caps(total=6000)
        team = self.team([self.member(mmr=2000)], status="pending")
        response = self.add(self.captain, team, self.member(mmr=1000))
        self.assertEqual(response.status_code, 201, response.content)
        response = self.add(self.captain, team, self.member(mmr=1))
        self.assert_code(response, 400, "mmr_cap_exceeded")

    def test_teammate_above_player_cap_does_not_block_valid_add(self) -> None:
        self.set_caps(player=6500)
        team = self.team(status="pending")
        star = self.member(mmr=7000)
        SeasonTeamMember.objects.create(team=team, user=star, role="substitute")
        response = self.add(self.captain, team, self.member(mmr=6500))
        self.assertEqual(response.status_code, 201, response.content)
        newcomer = self.member(mmr=6900)
        response = self.add(self.captain, team, newcomer, role="substitute")
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["member_user_id"], newcomer.pk)
        self.assertEqual(self.refusals(team).get().target_user_id, newcomer.pk)

    def test_admin_add_override_logs_all_violations(self) -> None:
        self.set_caps(total=6000, player=6500)
        team = self.team([self.member(mmr=2000)])
        star = self.member(mmr=6900)
        response = self.add(self.admin, team, star)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["cap_kind"], "player_max")
        response = self.add(self.admin, team, star, override_mmr_cap=True)
        self.assertEqual(response.status_code, 201, response.content)
        row = SeasonLog.objects.get(target_team=team, details__override_mmr_cap=True)
        self.assertEqual(
            row.details["violations"],
            [
                {
                    "cap_kind": "player_max",
                    "limit": 6500,
                    "actual": 6900,
                    "member_user_id": star.pk,
                },
                {
                    "cap_kind": "team_total",
                    "limit": 6000,
                    "actual": 11900,
                    "member_user_id": None,
                },
            ],
        )

    def test_approve_refused_then_override(self) -> None:
        self.set_caps(total=6000, player=6500)
        team = self.team([self.member(mmr=6900)], status="pending")
        admin = client_for(self.admin)
        response = admin.post(decision_url(team), {"status": "approved"}, format="json")
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["cap_kind"], "player_max")
        self.assertEqual(response.json()["mmr_cap"]["actual"], 6900)
        self.assertEqual(self.refusals(team).count(), 1)
        team.refresh_from_db()
        self.assertEqual(team.status, "pending")
        response = admin.post(
            decision_url(team),
            {"status": "approved", "override_mmr_cap": True},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        row = SeasonLog.objects.get(target_team=team, details__override_mmr_cap=True)
        self.assertEqual(
            [v["cap_kind"] for v in row.details["violations"]],
            ["player_max", "team_total"],
        )

    def test_approve_uses_chosen_division_caps(self) -> None:
        self.set_caps(total=90000)
        strict = Division.objects.create(
            season=self.season, name="Strict", order=2, team_mmr_total_cap=4000
        )
        team = self.team([self.member(mmr=2000)], status="pending")
        admin = client_for(self.admin)
        response = admin.post(
            decision_url(team),
            {"status": "approved", "division_id": strict.pk},
            format="json",
        )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["limit"], 4000)
        team.refresh_from_db()
        self.assertIsNone(team.division_id)
        response = admin.post(decision_url(team), {"status": "approved"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)

    def test_captain_refusal_actual_null_with_non_league_input(self) -> None:
        self.set_caps(total=6000)
        team = self.team([self.member(mmr=2000)], status="pending")
        newcomer = self.member(mmr=1500, league_member=True)
        response = self.add(self.captain, team, newcomer)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertIsNone(response.json()["mmr_cap"]["actual"])
        self.assertEqual(response.json()["mmr_cap"]["limit"], 6000)

    def test_captain_refusal_actual_int_when_all_league_members(self) -> None:
        self.set_caps(total=6000)
        mate = self.member(mmr=2000, league_member=True)
        team = self.team([mate], status="pending")
        newcomer = self.member(mmr=1500, league_member=True)
        response = self.add(self.captain, team, newcomer)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["actual"], 6500)

    def test_search_mode_add_refusal_records_one_lookup(self) -> None:
        self.set_caps(total=6000)
        team = self.team([self.member(mmr=2000)], status="pending")
        with patch.object(
            SeasonsMemberLookupThrottle, "allow_request", autospec=True
        ) as allow:
            allow.return_value = True
            captain = self.add(self.captain, team, self.member(mmr=1500))
            self.assertEqual(allow.call_count, 1)
            admin = self.add(self.admin, team, self.member(mmr=1500))
            self.assertEqual(allow.call_count, 1)
        self.assert_code(captain, 400, "mmr_cap_exceeded")
        self.assert_code(admin, 400, "mmr_cap_exceeded")

    def sub_team(
        self, sub_mmr: int, status: str = "pending"
    ) -> tuple[SeasonTeam, CustomUser]:
        team = self.team(status=status)
        sub = self.member(mmr=sub_mmr)
        SeasonTeamMember.objects.create(team=team, user=sub, role="substitute")
        return team, sub

    def promote(
        self, user: CustomUser, team: SeasonTeam, target: CustomUser, **body: Any
    ) -> Any:
        return client_for(user).patch(
            member_url(team, target), {"role": "player", **body}, format="json"
        )

    def test_captain_sub_to_player_breaking_total_refused(self) -> None:
        self.set_caps(total=5000)
        team, sub = self.sub_team(2500)
        response = self.promote(self.captain, team, sub)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        body = response.json()["mmr_cap"]
        self.assertEqual(body["cap_kind"], "team_total")
        self.assertIsNone(body["member_user_id"])
        self.assertEqual(body["limit"], 5000)
        self.assertEqual(self.row(team, sub).role, "substitute")
        row = self.refusals(team).get()
        self.assertIsNone(row.target_user_id)
        self.assertEqual(row.details["user_ids"], [sub.pk])
        self.assertFalse(
            SeasonLog.objects.filter(
                target_team=team, action="member_role_changed"
            ).exists()
        )

    def test_sub_to_player_at_total_cap_allowed(self) -> None:
        self.set_caps(total=5000)
        team, sub = self.sub_team(2000)
        response = self.promote(self.captain, team, sub)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.row(team, sub).role, "player")

    def test_over_total_team_can_demote_player(self) -> None:
        self.set_caps(total=2000)
        mate = self.member(mmr=2500)
        team = self.team([mate], status="pending")
        response = client_for(self.captain).patch(
            member_url(team, mate), {"role": "substitute"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.row(team, mate).role, "substitute")
        self.assertFalse(self.refusals(team).exists())

    def test_promote_sub_above_lowered_player_cap_allowed_when_total_ok(self) -> None:
        self.set_caps(total=20000, player=6500)
        team, sub = self.sub_team(7000)
        response = self.promote(self.captain, team, sub)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.row(team, sub).role, "player")

    def test_admin_role_change_override(self) -> None:
        self.set_caps(total=5000)
        team, sub = self.sub_team(2500, status="approved")
        response = self.promote(self.admin, team, sub)
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["actual"], 5500)
        response = self.promote(self.admin, team, sub, override_mmr_cap=True)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.row(team, sub).role, "player")
        row = SeasonLog.objects.get(target_team=team, details__override_mmr_cap=True)
        self.assertEqual(
            row.details["violations"],
            [
                {
                    "cap_kind": "team_total",
                    "limit": 5000,
                    "actual": 5500,
                    "member_user_id": None,
                }
            ],
        )
        team.refresh_from_db()
        self.assertEqual(team.status, "approved")

    def test_captain_role_change_override_forbidden(self) -> None:
        team, sub = self.sub_team(2500)
        response = self.promote(self.captain, team, sub, override_mmr_cap=True)
        self.assert_code(response, 403, "mmr_override_forbidden")
        self.assertEqual(self.row(team, sub).role, "substitute")

    def test_admin_transfer_promoting_sub_over_total_refused(self) -> None:
        self.set_caps(total=5000)
        team, sub = self.sub_team(2500, status="approved")
        response = client_for(self.admin).patch(
            team_url(team), {"captain_user_id": sub.pk}, format="json"
        )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["cap_kind"], "team_total")
        team.refresh_from_db()
        self.assertEqual(team.captain_id, self.captain.pk)
        self.assertEqual(self.row(team, sub).role, "substitute")
        self.assertEqual(self.refusals(team).get().details["user_ids"], [sub.pk])
        self.assertFalse(
            SeasonLog.objects.filter(
                target_team=team, action="captain_transferred"
            ).exists()
        )

    def test_admin_transfer_rolls_back_rename_on_refusal(self) -> None:
        self.set_caps(total=5000)
        team, sub = self.sub_team(2500, status="approved")
        original = team.name
        response = client_for(self.admin).patch(
            team_url(team),
            {"name": "Renamed", "captain_user_id": sub.pk},
            format="json",
        )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        team.refresh_from_db()
        self.assertEqual(team.name, original)

    def test_admin_transfer_succeeds_after_override_role_change(self) -> None:
        self.set_caps(total=5000)
        team, sub = self.sub_team(2500, status="approved")
        response = self.promote(self.admin, team, sub, override_mmr_cap=True)
        self.assertEqual(response.status_code, 200, response.content)
        response = client_for(self.admin).patch(
            team_url(team), {"captain_user_id": sub.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        team.refresh_from_db()
        self.assertEqual(team.captain_id, sub.pk)

    def test_search_mode_role_refusal_records_one_lookup(self) -> None:
        self.set_caps(total=5000)
        team, sub = self.sub_team(2500)
        with patch.object(
            SeasonsMemberLookupThrottle, "allow_request", autospec=True
        ) as allow:
            allow.return_value = True
            captain = self.promote(self.captain, team, sub)
            self.assertEqual(allow.call_count, 1)
            admin = self.promote(self.admin, team, sub)
            self.assertEqual(allow.call_count, 1)
        self.assert_code(captain, 400, "mmr_cap_exceeded")
        self.assert_code(admin, 400, "mmr_cap_exceeded")


AGGREGATE_FIELDS = ("total_mmr", "average_mmr", "max_member_mmr", "mmr_unknown_count")


class TeamMmrAggregatesTest(RosterBase):
    def set_caps(self, total: int | None = None, player: int | None = None) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            team_mmr_total_cap=total, player_mmr_cap=player
        )

    def view(self, user: CustomUser | None, team: SeasonTeam) -> dict[str, Any]:
        response = client_for(user).get(team_url(team))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def make_sub(self, team: SeasonTeam, user: CustomUser) -> None:
        SeasonTeamMember.objects.filter(team=team, user=user).update(role="substitute")

    def test_staff_sees_total_average_max_and_unknown_count(self) -> None:
        self.set_caps(total=25000, player=6500)
        mate = self.member(mmr=3100, league_member=True)
        unknown = self.member()
        sub = self.member(mmr=6000, league_member=True)
        team = self.team([mate, unknown, sub])
        self.make_sub(team, sub)
        data = self.view(self.staff, team)
        self.assertEqual(data["total_mmr"], 3000 + 3100)
        self.assertEqual(data["average_mmr"], round((3000 + 3100) / 2))
        self.assertEqual(data["max_member_mmr"], 6000)
        self.assertEqual(data["mmr_unknown_count"], 1)
        self.assertEqual(data["team_mmr_total_cap"], 25000)
        self.assertEqual(data["player_mmr_cap"], 6500)

    def test_captain_with_all_league_member_teammates_sees_total_and_average(
        self,
    ) -> None:
        mate = self.member(mmr=3100, league_member=True)
        sub = self.member(mmr=7000, league_member=True)
        team = self.team([mate, sub])
        self.make_sub(team, sub)
        data = self.view(self.captain, team)
        self.assertEqual(data["total_mmr"], 6100)
        self.assertEqual(data["average_mmr"], 3050)
        self.assertEqual(data["max_member_mmr"], 7000)
        self.assertIsNone(data["mmr_unknown_count"])

    def test_captain_with_non_league_teammate_sees_null_aggregates(self) -> None:
        mate = self.member(mmr=3100, league_member=True)
        outsider = self.member(mmr=4400)
        team = self.team([mate, outsider])
        data = self.view(self.captain, team)
        for name in AGGREGATE_FIELDS:
            self.assertIsNone(data[name], name)

    def test_non_league_substitute_hides_only_max(self) -> None:
        outsider = self.member(mmr=4400)
        team = self.team([self.member(mmr=3100, league_member=True), outsider])
        self.make_sub(team, outsider)
        data = self.view(self.captain, team)
        self.assertEqual(data["total_mmr"], 6100)
        self.assertEqual(data["average_mmr"], 3050)
        self.assertIsNone(data["max_member_mmr"])
        self.assertIsNone(data["mmr_unknown_count"])

    def test_anonymous_sees_caps_but_no_aggregates(self) -> None:
        self.set_caps(total=25000, player=6500)
        team = self.team([self.member(mmr=3100, league_member=True)])
        data = self.view(None, team)
        self.assertEqual(data["team_mmr_total_cap"], 25000)
        self.assertEqual(data["player_mmr_cap"], 6500)
        for name in AGGREGATE_FIELDS:
            self.assertIsNone(data[name], name)

    def test_caps_follow_division_override(self) -> None:
        self.set_caps(total=25000, player=6500)
        strict = Division.objects.create(
            season=self.season, name="Strict", order=2, team_mmr_total_cap=12000
        )
        team = make_team(self.season, self.captain, division=strict)
        data = self.view(None, team)
        self.assertEqual(data["team_mmr_total_cap"], 12000)
        self.assertEqual(data["player_mmr_cap"], 6500)

    def test_staff_display_equals_enforcement(self) -> None:
        self.set_caps(total=25000)
        mates = [self.member(mmr=mmr) for mmr in (6000, 6000, 6000, 4001)]
        team = self.team(mates, status="pending")
        self.assertEqual(self.view(self.staff, team)["total_mmr"], 25001)
        response = client_for(self.admin).post(
            decision_url(team), {"status": "approved"}, format="json"
        )
        self.assert_code(response, 400, "mmr_cap_exceeded")
        self.assertEqual(response.json()["mmr_cap"]["actual"], 25001)


class PrivateRosterRedactionTest(RosterBase):
    private = True

    def test_member_redaction_private_org(self) -> None:
        league_mate = self.member(mmr=3100, league_member=True)
        outsider_mate = self.member(mmr=4400)
        team = self.team([league_mate, outsider_mate], status="pending")
        SeasonTeam.objects.filter(pk=team.pk).update(
            status="approved", approved_at=timezone.now()
        )

        def payload(user: CustomUser | None) -> dict[str, Any]:
            response = client_for(user).get(team_url(team))
            self.assertEqual(response.status_code, 200, response.content)
            return response.json()

        def by_user(data: dict[str, Any]) -> dict[int, dict[str, Any]]:
            return {m["user"]["pk"]: m for m in data["members"]}

        captain_view = by_user(payload(self.captain))
        self.assertEqual(
            set(captain_view), {self.captain.pk, league_mate.pk, outsider_mate.pk}
        )
        self.assertIsNone(captain_view[outsider_mate.pk]["league_mmr"])
        self.assertIsNone(captain_view[outsider_mate.pk]["is_league_member"])
        self.assertEqual(captain_view[league_mate.pk]["league_mmr"], 3100)
        self.assertIsNone(payload(self.captain)["total_mmr"])
        self.assertIsNone(payload(self.captain)["average_mmr"])
        self.assertIsNone(payload(self.captain)["team_mmr_total_cap"])

        viewer = self.member(league_member=True)
        viewer_view = payload(viewer)
        self.assertEqual(set(by_user(viewer_view)), {self.captain.pk, league_mate.pk})
        self.assertEqual(by_user(viewer_view)[league_mate.pk]["league_mmr"], 3100)
        self.assertIsNone(viewer_view["total_mmr"])
        self.assertIsNone(viewer_view["average_mmr"])

        self.assertIsNone(payload(None)["members"])
        self.assertIsNone(payload(self.member())["members"])

        Season.objects.filter(pk=self.season.pk).update(team_mmr_total_cap=4200)
        staff_view = payload(self.staff)
        staff_members = by_user(staff_view)
        self.assertEqual(staff_members[outsider_mate.pk]["league_mmr"], 4400)
        self.assertFalse(staff_members[outsider_mate.pk]["is_league_member"])
        self.assertTrue(staff_members[league_mate.pk]["is_league_member"])
        self.assertEqual(staff_view["total_mmr"], 3000 + 3100 + 4400)
        self.assertEqual(staff_view["average_mmr"], round((3000 + 3100 + 4400) / 3))
        self.assertEqual(staff_view["team_mmr_total_cap"], 4200)

    def test_anonymous_diff_sees_null_before_and_after(self) -> None:
        team = self.team([self.member(mmr=3000)], status="pending")
        before = client_for(None).get(team_url(team))
        self.assertEqual(before.status_code, 404)
        SeasonTeam.objects.filter(pk=team.pk).update(
            status="approved", approved_at=timezone.now()
        )
        first = client_for(None).get(team_url(team)).json()
        SeasonTeamMember.objects.create(team=team, user=self.member(mmr=9000))
        second = client_for(None).get(team_url(team)).json()
        for data in (first, second):
            self.assertIsNone(data["members"])
            self.assertIsNone(data["total_mmr"])
            self.assertIsNone(data["average_mmr"])


class RosterAfterStartTest(RosterBase):
    def test_division_assign_refused_after_start(self) -> None:
        team = self.team()
        rival = make_team(self.season, self.member(), status="approved")
        upper = Division.objects.create(season=self.season, name="Upper", order=1)
        Season.objects.filter(pk=self.season.pk).update(
            status="registration_closed",
            season_starts_at=timezone.now() + timedelta(days=7),
        )
        self.season.refresh_from_db()
        start_season(self.season)
        for target in (team, rival):
            self.assert_code(
                client_for(self.admin).post(
                    team_division_url(target),
                    {"division_id": upper.pk},
                    format="json",
                ),
                400,
                "season_frozen",
            )
            target.refresh_from_db()
            self.assertEqual(
                target.division_id, self.season.divisions.get(is_default=True).pk
            )
