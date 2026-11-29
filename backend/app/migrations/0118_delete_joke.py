from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.recorder import MigrationRecorder
from django.db.migrations.state import StateApps

# The unreleased joke app (#986) ran these on dev, test and preview databases.
RETIRED_MIGRATIONS = (
    ("joke", "0001_move_joke_from_app"),
    ("app", "0118_move_joke_to_joke"),
)


def delete_joke_leftovers(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    alias = schema_editor.connection.alias
    content_type = apps.get_model("contenttypes", "ContentType")
    content_type.objects.using(alias).filter(
        app_label__in=["app", "joke"], model="joke"
    ).delete()
    recorder = MigrationRecorder(schema_editor.connection)
    for app_label, name in RETIRED_MIGRATIONS:
        recorder.migration_qs.filter(app=app_label, name=name).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("app", "0117_move_user_models_to_user"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.DeleteModel(name="Joke"),
        migrations.RunPython(delete_joke_leftovers, migrations.RunPython.noop),
    ]
