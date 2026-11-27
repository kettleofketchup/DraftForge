import uuid

import django.db.models.deletion
from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


def install_protection(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "sqlite":
        raise RuntimeError("Immutable history requires SQLite protection.")
    for operation in ("UPDATE", "DELETE"):
        schema_editor.execute(
            f"CREATE TRIGGER teamstate_no_{operation.lower()} BEFORE {operation} ON tournament_teamstate "
            "BEGIN SELECT RAISE(ABORT, 'Immutable historical record'); END"
        )


def remove_protection(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for operation in ("update", "delete"):
        schema_editor.execute(f"DROP TRIGGER IF EXISTS teamstate_no_{operation}")


class Migration(migrations.Migration):

    dependencies = [
        ("tournament", "0003_game_scheduled_status_to_pending"),
    ]

    operations = [
        migrations.AlterField(
            model_name="teamlog",
            name="action",
            field=models.CharField(
                choices=[
                    ("creation", "Creation"),
                    ("rollout_baseline", "Rollout Baseline"),
                    ("state_change", "State Change"),
                    ("capture_refresh", "Capture Refresh"),
                    ("lineup_capture", "Lineup Capture"),
                    ("set_captain", "Set Captain"),
                    ("set_deputy", "Set Deputy"),
                    ("mark_dropout", "Mark Dropout"),
                    ("restore_member", "Restore Member"),
                    ("add_standin", "Add Stand-in"),
                    ("remove_standin", "Remove Stand-in"),
                    ("sub_in", "Sub In"),
                    ("rename", "Rename"),
                    ("legacy_patch", "Legacy Patch"),
                    ("system_succession", "System Succession"),
                    ("empty_team_kept", "Empty Team Kept"),
                    ("team_deleted", "Team Deleted"),
                    ("materialize", "Materialize"),
                    ("replace_captain", "Replace Captain"),
                    ("set_placement", "Set Placement"),
                ],
                max_length=32,
            ),
        ),
        migrations.CreateModel(
            name="TeamState",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("team_identity_id", models.PositiveIntegerField()),
                ("revision", models.PositiveIntegerField()),
                ("schema_version", models.PositiveSmallIntegerField(default=1)),
                ("recorded_at", models.DateTimeField(auto_now_add=True)),
                (
                    "origin",
                    models.CharField(
                        choices=[
                            ("creation", "Creation"),
                            ("rollout_baseline", "Rollout baseline"),
                            ("mutation", "Mutation"),
                            ("capture_refresh", "Capture refresh"),
                        ],
                        max_length=32,
                    ),
                ),
                ("organization_id", models.PositiveIntegerField(blank=True, null=True)),
                ("league_id", models.PositiveIntegerField(blank=True, null=True)),
                ("tournament_id", models.PositiveIntegerField(blank=True, null=True)),
                ("payload", models.JSONField()),
            ],
            options={
                "abstract": False,
                "base_manager_name": "objects",
                "default_manager_name": "objects",
                "indexes": [
                    models.Index(
                        fields=["tournament_id", "recorded_at"],
                        name="team_state_scope_recorded",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("team_identity_id", "revision"),
                        name="team_state_unique_revision",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("revision__gte", 1)),
                        name="team_state_positive_revision",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("schema_version", 1)),
                        name="team_state_schema_v1",
                    ),
                ],
            },
        ),
        migrations.AddField(
            model_name="teamlog",
            name="after_state",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="after_logs",
                to="tournament.teamstate",
            ),
        ),
        migrations.AddField(
            model_name="teamlog",
            name="before_state",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="before_logs",
                to="tournament.teamstate",
            ),
        ),
        migrations.RunPython(install_protection, remove_protection),
    ]
