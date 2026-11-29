from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from django.test import SimpleTestCase, TransactionTestCase
from django.urls import Resolver404, resolve

BEFORE_REMOVAL = [("app", "0117_move_user_models_to_user")]
REMOVAL = [("app", "0118_delete_joke")]
RETIRED_MIGRATIONS = [
    ("joke", "0001_move_joke_from_app"),
    ("app", "0118_move_joke_to_joke"),
]


def _tables() -> list[str]:
    return connection.introspection.table_names()


class TangoesRemovedTest(SimpleTestCase):
    def test_tangoes_routes_are_gone(self) -> None:
        for path in ("/api/jokes/tangoes/", "/api/jokes/tangoes/buy/"):
            with self.subTest(path=path), self.assertRaises(Resolver404):
                resolve(path)

    def test_joke_model_is_gone(self) -> None:
        with self.assertRaises(LookupError):
            apps.get_model("app", "Joke")


class JokeRemovalMigrationTest(TransactionTestCase):
    def tearDown(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        ContentType.objects.clear_cache()
        super().tearDown()

    def _migrate(self, targets: list[tuple[str, str]]) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        ContentType.objects.clear_cache()

    def test_forward_drops_table_contenttype_and_grants(self) -> None:
        self._migrate(BEFORE_REMOVAL)
        self.assertIn("app_joke", _tables())
        content_type, _ = ContentType.objects.get_or_create(
            app_label="app", model="joke"
        )
        permission, _ = Permission.objects.get_or_create(
            content_type=content_type,
            codename="change_joke",
            defaults={"name": "Can change Joke"},
        )
        group = Group.objects.create(name="joke_removal")
        group.permissions.add(permission)

        self._migrate(REMOVAL)

        self.assertNotIn("app_joke", _tables())
        self.assertFalse(
            ContentType.objects.filter(app_label="app", model="joke").exists()
        )
        self.assertFalse(Permission.objects.filter(pk=permission.pk).exists())
        self.assertFalse(group.permissions.exists())

    def test_forward_cleans_up_after_the_unreleased_joke_app(self) -> None:
        self._migrate(BEFORE_REMOVAL)
        content_type = ContentType.objects.create(app_label="joke", model="joke")
        permission = Permission.objects.create(
            content_type=content_type, codename="view_joke", name="Can view Joke"
        )
        group = Group.objects.create(name="joke_app_removal")
        group.permissions.add(permission)
        recorder = MigrationRecorder(connection)
        for app_label, name in RETIRED_MIGRATIONS:
            recorder.record_applied(app_label, name)

        self._migrate(REMOVAL)

        self.assertFalse(ContentType.objects.filter(pk=content_type.pk).exists())
        self.assertFalse(group.permissions.exists())
        applied = set(MigrationRecorder(connection).applied_migrations())
        self.assertFalse(applied & set(RETIRED_MIGRATIONS))

    def test_reverse_recreates_empty_table(self) -> None:
        self._migrate(REMOVAL)
        self.assertNotIn("app_joke", _tables())

        self._migrate(BEFORE_REMOVAL)

        self.assertIn("app_joke", _tables())
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM app_joke")
            self.assertEqual(cursor.fetchone()[0], 0)
