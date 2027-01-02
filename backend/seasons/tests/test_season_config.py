from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase

from seasons.api_schemas import (
    SeasonConfigIn,
    SeasonConfigOut,
    SeasonDetail,
    SeasonUpdate,
)
from seasons.models import SeasonTemplate
from seasons.models.config import SeasonConfigFields
from seasons.serializers.season import SEASON_CONFIG_FIELDS
from seasons.tests.fixtures import make_org_league

DATES = {
    "registration_opens_at",
    "registration_closes_at",
    "roster_lock_at",
    "season_starts_at",
}


class SeasonConfigParityTest(SimpleTestCase):
    def test_every_layer_names_the_same_settings(self) -> None:
        columns = {f.name for f in SeasonConfigFields._meta.local_fields}
        self.assertIn("notifications", columns)
        columns -= {"notifications"}
        self.assertEqual(columns, set(SeasonConfigIn.model_fields))
        self.assertEqual(columns, set(SeasonConfigOut.model_fields))
        self.assertEqual(
            columns, set(SeasonUpdate.model_fields) - DATES - {"name", "description"}
        )
        self.assertEqual(set(SEASON_CONFIG_FIELDS), columns | DATES)

    def test_notifications_stay_out_of_the_public_and_update_shapes(self) -> None:
        for model in (SeasonConfigOut, SeasonUpdate, SeasonDetail):
            with self.subTest(model=model.__name__):
                self.assertNotIn("notifications", model.model_fields)


class SeasonTemplateModelTest(TestCase):
    def setUp(self) -> None:
        _, self.league = make_org_league()
        self.template = SeasonTemplate.objects.create(
            league=self.league, name="Standard", is_default=True
        )

    def assert_refused(self, constraint: str, **fields: object) -> None:
        with (
            self.assertRaisesMessage(IntegrityError, constraint),
            transaction.atomic(),
        ):
            SeasonTemplate.objects.create(league=self.league, **fields)

    def test_name_is_unique_per_league(self) -> None:
        self.assert_refused("seasons_seasontemplate.name", name="Standard")

    def test_one_default_per_league(self) -> None:
        self.assert_refused(
            "seasons_seasontemplate.league_id", name="Other", is_default=True
        )

    def test_weekday_out_of_range_is_refused(self) -> None:
        self.assert_refused(
            "seasons_template_weekday_range", name="Other", match_weekday=7
        )

    def test_two_leagues_can_share_a_name(self) -> None:
        _, other = make_org_league()
        SeasonTemplate.objects.create(league=other, name="Standard", is_default=True)
        self.assertEqual(SeasonTemplate.objects.filter(name="Standard").count(), 2)

    def test_default_template_is_listed_first(self) -> None:
        SeasonTemplate.objects.create(league=self.league, name="Alpha")
        self.assertEqual(
            [t.name for t in self.league.season_templates.all()],
            ["Standard", "Alpha"],
        )

    def test_deleting_the_league_deletes_its_templates(self) -> None:
        self.league.delete()
        self.assertFalse(SeasonTemplate.objects.exists())
