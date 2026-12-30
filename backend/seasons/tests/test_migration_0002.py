from django_test_migrations.contrib.unittest_case import MigratorTestCase

OLD = ("seasons", "0001_initial")
NEW = ("seasons", "0002_mmr_total_and_player_caps")


class ForwardConversionTest(MigratorTestCase):
    migrate_from = OLD
    migrate_to = NEW

    def prepare(self) -> None:
        League = self.old_state.apps.get_model("league", "League")
        Season = self.old_state.apps.get_model("seasons", "Season")
        Division = self.old_state.apps.get_model("seasons", "Division")
        league = League.objects.create(name="Migration league")
        capped = Season.objects.create(league=league, number=1, mmr_cap=4000)
        uncapped = Season.objects.create(league=league, number=2)
        Division.objects.create(season=capped, name="Main", mmr_cap=4000)
        Division.objects.create(season=uncapped, name="Main")
        self.capped_id = capped.pk
        self.uncapped_id = uncapped.pk

    def test_average_becomes_total_times_five(self) -> None:
        Season = self.new_state.apps.get_model("seasons", "Season")
        Division = self.new_state.apps.get_model("seasons", "Division")
        capped = Season.objects.get(pk=self.capped_id)
        self.assertEqual(capped.team_mmr_total_cap, 20000)
        self.assertIsNone(capped.player_mmr_cap)
        division = Division.objects.get(season_id=self.capped_id)
        self.assertEqual(division.team_mmr_total_cap, 20000)
        self.assertIsNone(division.player_mmr_cap)
        uncapped = Season.objects.get(pk=self.uncapped_id)
        self.assertIsNone(uncapped.team_mmr_total_cap)
        self.assertIsNone(
            Division.objects.get(season_id=self.uncapped_id).team_mmr_total_cap
        )


class ReverseConversionTest(MigratorTestCase):
    migrate_from = NEW
    migrate_to = OLD

    def prepare(self) -> None:
        League = self.old_state.apps.get_model("league", "League")
        Season = self.old_state.apps.get_model("seasons", "Season")
        Division = self.old_state.apps.get_model("seasons", "Division")
        league = League.objects.create(name="Reverse league")
        self.ids: dict[int, int | None] = {}
        for number, total in enumerate((20000, 20003, 3, None), start=1):
            season = Season.objects.create(
                league=league,
                number=number,
                team_mmr_total_cap=total,
                player_mmr_cap=6500,
            )
            self.ids[season.pk] = total
        self.division_id = Division.objects.create(
            season_id=next(iter(self.ids)), name="Main", team_mmr_total_cap=20003
        ).pk

    def test_total_becomes_ceiling_average_at_least_one(self) -> None:
        Season = self.new_state.apps.get_model("seasons", "Season")
        Division = self.new_state.apps.get_model("seasons", "Division")
        expected = {20000: 4000, 20003: 4001, 3: 1, None: None}
        for pk, total in self.ids.items():
            with self.subTest(total=total):
                self.assertEqual(Season.objects.get(pk=pk).mmr_cap, expected[total])
        self.assertEqual(Division.objects.get(pk=self.division_id).mmr_cap, 4001)
