from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from seasons.migrations._quiet import turn_off_in_running_seasons

QUIET_KEYS: tuple[str, ...] = ("season.match_time_changed",)


def forwards(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    turn_off_in_running_seasons(apps, QUIET_KEYS)


class Migration(migrations.Migration):
    dependencies = [
        ("seasons", "0005_quiet_roster_messages"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
