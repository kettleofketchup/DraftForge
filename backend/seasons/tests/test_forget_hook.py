from io import StringIO
from unittest.mock import MagicMock, patch

from django.contrib.admin.sites import site as admin_site
from django.core.management import call_command
from django.http import HttpRequest
from django.test import RequestFactory, TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from app.admin import CustomUserAdmin
from app.models import CustomUser
from seasons.models import Season, SeasonLog, SeasonTeam, SeasonTeamMember
from seasons.models.choices import LeftReason, MemberRole, TeamStatus
from seasons.tests.fixtures import (
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)


class ForgetHookTests(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.season = make_season(self.league, status="regular_season")
        self.site_admin = CustomUser.objects.create_superuser(
            username="season_forget_admin", password="x"
        )

    def _api_delete(self, user: CustomUser) -> None:
        client = APIClient()
        client.force_authenticate(self.site_admin)
        response = client.delete(reverse("users-detail", args=[user.pk]))
        self.assertEqual(response.status_code, 204, response.content)
        self.assertFalse(CustomUser.objects.filter(pk=user.pk).exists())

    def _admin_request(self) -> HttpRequest:
        request = RequestFactory().post("/admin/app/customuser/")
        request.user = self.site_admin
        return request

    def _history_user(self) -> tuple[CustomUser, SeasonTeamMember]:
        user = make_org_member(self.org)
        captain = make_org_member(self.org)
        team = make_team(self.season, captain)
        row = SeasonTeamMember.objects.create(
            team=team, user=user, active=False, left_reason="removed"
        )
        return user, row

    def _captain_team(self) -> tuple[CustomUser, CustomUser, SeasonTeam]:
        captain = make_org_member(self.org)
        mate = make_org_member(self.org)
        team = make_team(self.season, captain, [mate])
        return captain, mate, team

    def _assert_captain_passed(
        self, captain_pk: int, mate: CustomUser, team: SeasonTeam
    ) -> None:
        team.refresh_from_db()
        self.assertEqual(team.captain_id, mate.pk)
        self.assertEqual(team.status, TeamStatus.APPROVED)
        row = SeasonTeamMember.objects.get(team=team, user__isnull=True)
        self.assertFalse(row.active)
        self.assertEqual(row.left_reason, LeftReason.FORGOTTEN)
        self.assertFalse(SeasonTeamMember.objects.filter(user_id=captain_pk).exists())

    def test_delete_user_with_inactive_history_nulls_rows(self) -> None:
        user, row = self._history_user()

        self._api_delete(user)

        row.refresh_from_db()
        self.assertIsNone(row.user_id)
        self.assertFalse(row.active)
        self.assertEqual(row.left_reason, "removed")
        log = SeasonLog.objects.get(
            season=self.season, action="identity_forgotten", details__change="nulled"
        )
        self.assertIsNone(log.target_user_id)
        self.assertEqual(log.details["member_ids"], [row.pk])

    def test_delete_active_captain_mid_season_passes_captaincy(self) -> None:
        captain, mate, team = self._captain_team()
        captain_pk = captain.pk

        self._api_delete(captain)

        self._assert_captain_passed(captain_pk, mate, team)
        self.assertTrue(
            SeasonLog.objects.filter(
                target_team=team, action="captain_transferred"
            ).exists()
        )

    def test_delete_last_member_withdraws_team(self) -> None:
        captain = make_org_member(self.org)
        team = make_team(self.season, captain)

        self._api_delete(captain)

        team.refresh_from_db()
        self.assertEqual(team.status, TeamStatus.WITHDRAWN)
        self.assertIsNotNone(team.withdrawn_at)
        self.assertIsNone(team.captain_id)
        row = SeasonTeamMember.objects.get(team=team)
        self.assertIsNone(row.user_id)
        self.assertEqual(row.left_reason, LeftReason.FORGOTTEN)

    def test_forget_captain_with_only_substitutes_left(self) -> None:
        captain = make_org_member(self.org)
        sub = make_org_member(self.org)
        team = make_team(self.season, captain)
        SeasonTeamMember.objects.create(team=team, user=sub, role="substitute")

        self._api_delete(captain)

        team.refresh_from_db()
        self.assertEqual(team.status, TeamStatus.APPROVED)
        self.assertEqual(team.captain_id, sub.pk)
        captain_row = SeasonTeamMember.objects.get(team=team, user=sub)
        self.assertTrue(captain_row.active)
        self.assertEqual(captain_row.role, MemberRole.PLAYER)
        self.assertTrue(
            SeasonLog.objects.filter(
                target_team=team, action="member_role_changed"
            ).exists()
        )

    def test_forget_completed_season_captain_only_nulls(self) -> None:
        captain, mate, team = self._captain_team()
        Season.objects.filter(pk=self.season.pk).update(status="completed")

        self._api_delete(captain)

        team.refresh_from_db()
        self.assertIsNone(team.captain_id)
        self.assertEqual(team.status, TeamStatus.APPROVED)

    def test_admin_delete_model_and_delete_queryset(self) -> None:
        history_user, row = self._history_user()
        captain, mate, team = self._captain_team()
        captain_pk = captain.pk
        model_admin = CustomUserAdmin(CustomUser, admin_site)

        model_admin.delete_model(self._admin_request(), history_user)
        row.refresh_from_db()
        self.assertIsNone(row.user_id)

        model_admin.delete_queryset(
            self._admin_request(), CustomUser.objects.filter(pk=captain_pk)
        )
        self.assertFalse(CustomUser.objects.filter(pk=captain_pk).exists())
        self._assert_captain_passed(captain_pk, mate, team)

        other_history, other_row = self._history_user()
        other_captain, other_mate, other_team = self._captain_team()
        pks = [other_history.pk, other_captain.pk]
        model_admin.delete_queryset(
            self._admin_request(), CustomUser.objects.filter(pk__in=pks)
        )
        self.assertFalse(CustomUser.objects.filter(pk__in=pks).exists())
        other_row.refresh_from_db()
        self.assertIsNone(other_row.user_id)
        self._assert_captain_passed(other_captain.pk, other_mate, other_team)

    def test_admin_delete_confirmation_page_has_no_protected(self) -> None:
        captain, mate, team = self._captain_team()
        captain_pk = captain.pk
        self.client.force_login(self.site_admin)
        url = f"/admin/app/customuser/{captain_pk}/delete/"

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["protected"]), [])
        self.assertFalse(response.context["perms_lacking"])

        response = self.client.post(url, {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(CustomUser.objects.filter(pk=captain_pk).exists())
        self._assert_captain_passed(captain_pk, mate, team)

    def test_sync_prod_users_clears_seasons(self) -> None:
        captain, mate, team = self._captain_team()
        response = MagicMock()
        response.json.return_value = []
        response.raise_for_status.return_value = None

        with patch(
            "user.management.commands.sync_prod_users.requests.get",
            return_value=response,
        ):
            call_command("sync_prod_users", stdout=StringIO())

        self.assertFalse(Season.objects.exists())
        self.assertFalse(SeasonTeam.objects.exists())
        self.assertFalse(SeasonTeamMember.objects.exists())
        self.assertFalse(CustomUser.objects.filter(pk=captain.pk).exists())
