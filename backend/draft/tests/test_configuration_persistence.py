from contextvars import Context
from copy import deepcopy

from django.test import TestCase, override_settings
from django.utils import timezone

from draft.catalogs.fixture_profiles import synthetic_registry
from draft.catalogs.registry import get_registry
from draft.catalogs.schemas import PresetSelection
from draft.catalogs.validation import ConfigurationError
from draft.models import DraftOptions, HeroDraft
from draft.services.configuration.persistence import persist_reset_configuration
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from tournament.models import Game, Tournament


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class ConfigurationPersistenceTests(TestCase):
    def setUp(self) -> None:
        self.tournament = Tournament.objects.create(
            name="Configuration persistence", date_played=timezone.now()
        )
        self.game = Game.objects.create(tournament=self.tournament)
        self.selection = {
            "schema_version": 1,
            "preset_key": "synthetic-deadlock-16",
            "preset_version": "1",
        }
        self.baseline = get_registry().default_dota().model_dump(mode="json")

    def bind(self, game: Game, profile: str = "synthetic-v1") -> None:
        subject = RegistrySubject(kind="game", pk=game.pk)
        bind_fixture_subject(subject, profile)
        self.addCleanup(unbind_fixture_subject, subject)

    def deadlock(self, *, configured: bool = True) -> None:
        self.tournament.game_type = 2
        self.tournament.people_per_team = 6
        self.tournament.save(update_fields=["game_type", "people_per_team"])
        if configured:
            DraftOptions.objects.create(
                tournament=self.tournament, hero_draft_config=self.selection
            )
        self.bind(self.game)

    def test_missing_snapshot_resolves_owner_default_without_sharing_json(self) -> None:
        first = HeroDraft.objects.create(game=self.game)
        second = HeroDraft.objects.create(game=Game.objects.create())
        self.assertEqual(first.draft_config, self.baseline)
        self.assertEqual(first.configuration_revision, 1)
        first.draft_config["eligible_hero_ids"].clear()
        self.assertEqual(second.draft_config, self.baseline)

    def test_dota_default_is_resolved_from_game_subject(self) -> None:
        self.bind(self.game, "synthetic-v2")
        draft = HeroDraft.objects.create(game=self.game)
        self.assertEqual(draft.draft_config["catalog_version"], "3")

    def test_synthetic_creation_uses_persisted_game_ancestry_in_fresh_context(
        self,
    ) -> None:
        self.deadlock()
        draft = Context().run(HeroDraft.objects.create, game=self.game)
        self.assertEqual(draft.draft_config["game_type"], 2)
        draft.state = "rolling"
        Context().run(draft.save, update_fields=["state"])
        self.assertEqual(HeroDraft.objects.get(pk=draft.pk).state, "rolling")
        unrelated = Game.objects.create()
        with self.assertRaises(ConfigurationError):
            HeroDraft.objects.create(game=unrelated, draft_config=draft.draft_config)

    def test_unconfigured_deadlock_never_falls_back_to_dota(self) -> None:
        self.deadlock(configured=False)
        with self.assertRaises(ConfigurationError) as caught:
            HeroDraft.objects.create(game=self.game)
        self.assertEqual(caught.exception.code, "deadlock_preset_required")
        self.assertFalse(HeroDraft.objects.exists())

    def test_explicit_snapshot_must_match_new_owner(self) -> None:
        self.deadlock()
        with self.assertRaises(ConfigurationError):
            HeroDraft.objects.create(game=self.game, draft_config=self.baseline)
        invalid = deepcopy(self.baseline)
        invalid["catalog_key"] = "unknown"
        with self.assertRaises(ConfigurationError):
            HeroDraft.objects.create(game=Game.objects.create(), draft_config=invalid)

    def test_historical_dota_in_deadlock_remains_savable(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        self.deadlock(configured=False)
        draft.state = "rolling"
        draft.save()
        self.assertEqual(draft.draft_config, self.baseline)

    def test_ordinary_save_cannot_change_config_or_revision(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        for field, value in (("configuration_revision", 2), ("draft_config", {})):
            with self.subTest(field=field):
                draft.refresh_from_db()
                setattr(draft, field, value)
                with self.assertRaises(ConfigurationError):
                    draft.save()
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 1)
        self.assertEqual(draft.draft_config, self.baseline)

    def test_update_fields_does_not_write_excluded_in_memory_config(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        draft.draft_config = {}
        draft.configuration_revision = 99
        draft.state = "rolling"
        draft.save(update_fields=["state"])
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 1)
        self.assertEqual(draft.draft_config, self.baseline)
        self.assertEqual(draft.state, "rolling")

    def test_queryset_and_bulk_update_reject_configuration_writes(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        for field, value in (
            ("draft_config", self.baseline),
            ("configuration_revision", 2),
        ):
            with self.subTest(field=field):
                with self.assertRaises(ConfigurationError):
                    HeroDraft.objects.filter(pk=draft.pk).update(**{field: value})
                setattr(draft, field, value)
                with self.assertRaises(ConfigurationError):
                    HeroDraft.objects.bulk_update([draft], [field])

    def test_bulk_create_validates_every_object_before_writing(self) -> None:
        other = Game.objects.create()
        drafts = [
            HeroDraft(game=self.game, draft_config=self.baseline),
            HeroDraft(game=other, draft_config={}),
        ]
        with self.assertRaises(ConfigurationError):
            HeroDraft.objects.bulk_create(drafts)
        self.assertFalse(HeroDraft.objects.exists())
        self.deadlock()
        with self.assertRaises(ConfigurationError):
            HeroDraft.objects.bulk_create(
                [HeroDraft(game=self.game, draft_config=self.baseline)]
            )
        self.assertFalse(HeroDraft.objects.exists())

    def test_bulk_create_missing_snapshot_is_owner_aware(self) -> None:
        self.deadlock(configured=False)
        with self.assertRaises(ConfigurationError):
            HeroDraft.objects.bulk_create([HeroDraft(game=self.game)])
        self.assertFalse(HeroDraft.objects.exists())

    def test_initial_revision_must_be_one(self) -> None:
        for revision in (0, -1, True, 2):
            with self.subTest(revision=revision):
                with self.assertRaises(ConfigurationError):
                    HeroDraft.objects.create(
                        game=self.game, configuration_revision=revision
                    )

    def test_reset_persistence_accepts_same_lineage_and_increments_once(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        self.bind(self.game, "synthetic-v2")
        config = synthetic_registry("synthetic-v2").default_dota()
        persist_reset_configuration(draft, config)
        self.assertEqual(draft.configuration_revision, 2)
        self.assertEqual(draft.draft_config, config.model_dump(mode="json"))
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 2)
        draft.save(update_fields=["state"])

    def test_reset_persistence_rejects_lineage_change_without_mutation(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        self.bind(self.game)
        config = synthetic_registry().resolve(
            PresetSelection.model_validate(self.selection)
        )
        with self.assertRaises(ConfigurationError) as caught:
            persist_reset_configuration(draft, config)
        self.assertEqual(caught.exception.code, "catalog_change_requires_new_draft")
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 1)
        self.assertEqual(draft.draft_config, self.baseline)

    def test_base_manager_cannot_bypass_configuration_guards(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        with self.assertRaises(ConfigurationError):
            HeroDraft._base_manager.filter(pk=draft.pk).update(configuration_revision=3)

    def test_new_instance_with_existing_pk_cannot_overwrite_configuration(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        self.bind(self.game, "synthetic-v2")
        duplicate = HeroDraft(pk=draft.pk, game=self.game)
        with self.assertRaises(ConfigurationError):
            duplicate.save()
        draft.refresh_from_db()
        self.assertEqual(draft.draft_config, self.baseline)

    def test_stale_full_save_cannot_overwrite_reset_revision(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        stale = HeroDraft.objects.get(pk=draft.pk)
        persist_reset_configuration(draft, get_registry().default_dota())
        with self.assertRaises(ConfigurationError):
            stale.save()
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 2)

    def test_reset_recognition_uses_saved_draft_subject_not_in_memory_game(
        self,
    ) -> None:
        self.deadlock()
        draft = HeroDraft.objects.create(game=self.game)
        config = synthetic_registry().resolve(
            PresetSelection.model_validate(self.selection)
        )
        unrelated = Game.objects.create()
        unbind_fixture_subject(RegistrySubject(kind="game", pk=self.game.pk))
        self.bind(unrelated)
        draft.game = unrelated
        with self.assertRaises(ConfigurationError):
            Context().run(persist_reset_configuration, draft, config)
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 1)
        self.assertEqual(draft.game_id, self.game.pk)

    def test_equivalent_python_numbers_are_not_equivalent_snapshot_json(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        for value in (True, 1.0):
            with self.subTest(value=value):
                draft.refresh_from_db()
                draft.draft_config["eligible_hero_ids"][0] = value
                with self.assertRaises(ConfigurationError):
                    draft.save(update_fields=["draft_config"])

    def test_update_fields_accepts_a_generator_without_consuming_it(self) -> None:
        draft = HeroDraft.objects.create(game=self.game)
        draft.state = "rolling"
        draft.save(update_fields=(field for field in ["state"]))
        draft.refresh_from_db()
        self.assertEqual(draft.state, "rolling")
