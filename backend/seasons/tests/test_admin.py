from django.contrib import admin
from django.test import RequestFactory, TestCase

from app.models import CustomUser
from seasons.models import (
    Division,
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonGame,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)

READ_ONLY_MODELS = (
    Season,
    Division,
    SeasonTeam,
    SeasonTeamMember,
    SeasonMatch,
    SeasonGame,
    RescheduleProposal,
    SeasonLog,
)


class SeasonAdminTests(TestCase):
    def setUp(self) -> None:
        self.request = RequestFactory().get("/admin/")
        self.request.user = CustomUser.objects.create_superuser(
            username="season_admin_root", password="x"
        )

    def test_season_admins_read_only(self) -> None:
        for model in READ_ONLY_MODELS:
            with self.subTest(model=model.__name__):
                model_admin = admin.site._registry[model]
                self.assertFalse(model_admin.has_add_permission(self.request))
                self.assertFalse(model_admin.has_change_permission(self.request))
                self.assertFalse(model_admin.has_delete_permission(self.request))
                self.assertTrue(model_admin.has_view_permission(self.request))

    def test_settings_admin_editable(self) -> None:
        model_admin = admin.site._registry[LeagueSeasonSettings]
        self.assertTrue(model_admin.has_add_permission(self.request))
        self.assertTrue(model_admin.has_change_permission(self.request))
