from django.apps import apps
from django.test import SimpleTestCase

from events import models
from events.models import discord


class ModelImportTests(SimpleTestCase):
    def test_discord_model_exports(self) -> None:
        self.assertIs(models.DiscordEventConfigMixin, discord.DiscordEventConfigMixin)
        self.assertIs(models.discord_id_validator, discord.discord_id_validator)
        self.assertTrue(models.DiscordEventConfigMixin._meta.abstract)
        self.assertEqual(models.DiscordEventConfigMixin._meta.app_label, "events")

    def test_concrete_models_keep_registration(self) -> None:
        for model in (models.Event, models.EventRepeater, models.OrgEventDefaults):
            with self.subTest(model=model.__name__):
                self.assertEqual(model.__module__, "events.models")
                self.assertIs(apps.get_model("events", model.__name__), model)

    def test_validator_keeps_serialized_path(self) -> None:
        self.assertEqual(
            models.discord_id_validator.deconstruct(),
            (
                "django.core.validators.RegexValidator",
                (r"^(\d{17,20})?$", "Must be a valid Discord snowflake ID"),
                {},
            ),
        )
