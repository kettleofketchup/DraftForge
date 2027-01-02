from django_test_migrations.contrib.unittest_case import MigratorTestCase

from seasons.notices.schemas import default_notifications, disabled_notifications

OLD = ("seasons", "0003_season_template")
NEW = ("seasons", "0004_notifications")


class ForwardTest(MigratorTestCase):
    migrate_from = OLD
    migrate_to = NEW

    def prepare(self) -> None:
        apps = self.old_state.apps
        league = apps.get_model("league", "League").objects.create(name="Old league")
        self.league_id = league.pk
        self.season_id = (
            apps.get_model("seasons", "Season")
            .objects.create(league=league, number=1)
            .pk
        )
        self.template_id = (
            apps.get_model("seasons", "SeasonTemplate")
            .objects.create(league=league, name="Standard")
            .pk
        )

    def test_existing_seasons_stay_off_and_new_ones_are_on(self) -> None:
        Season = self.new_state.apps.get_model("seasons", "Season")
        SeasonTemplate = self.new_state.apps.get_model("seasons", "SeasonTemplate")
        self.assertEqual(
            Season.objects.get(pk=self.season_id).notifications,
            disabled_notifications(),
        )
        self.assertEqual(
            SeasonTemplate.objects.get(pk=self.template_id).notifications,
            default_notifications(),
        )
        self.assertEqual(
            Season.objects.create(league_id=self.league_id, number=2).notifications,
            default_notifications(),
        )


class ReverseTest(MigratorTestCase):
    migrate_from = NEW
    migrate_to = OLD

    def prepare(self) -> None:
        apps = self.old_state.apps
        league = apps.get_model("league", "League").objects.create(name="New league")
        self.season_id = (
            apps.get_model("seasons", "Season")
            .objects.create(league=league, number=1)
            .pk
        )

    def test_reverse_keeps_the_season(self) -> None:
        Season = self.new_state.apps.get_model("seasons", "Season")
        season = Season.objects.get(pk=self.season_id)
        self.assertFalse(hasattr(season, "notifications"))
