from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps


def delete_joke_content_type(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    content_type = apps.get_model("contenttypes", "ContentType")
    content_type.objects.using(schema_editor.connection.alias).filter(
        app_label="app", model="joke"
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("app", "0117_move_user_models_to_user"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.DeleteModel(name="Joke"),
        migrations.RunPython(delete_joke_content_type, migrations.RunPython.noop),
    ]
