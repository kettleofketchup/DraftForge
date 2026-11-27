import django.db.models.deletion
import tournament.fields
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("league", "0005_leagueuser_mmr_verification"),
        ("tournament", "0004_team_states"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
        migrations.CreateModel(
            name="TeamDropinMember",
            fields=[
                (
                    "id",
                    models.AutoField(primary_key=True, serialize=False),
                ),
                (
                    "customuser",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="tournament.team",
                    ),
                ),
            ],
            options={
                "db_table": "app_team_dropin_members",
                "abstract": False,
                "base_manager_name": "objects",
                "default_manager_name": "objects",
                "unique_together": {("team", "customuser")},
            },
        ),
        migrations.AlterField(
            model_name="team",
            name="dropin_members",
            field=tournament.fields.RecordedRosterManyToManyField(
                blank=True,
                related_name="teams_as_dropin",
                through="tournament.TeamDropinMember",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name="TeamLeagueUser",
            fields=[
                (
                    "id",
                    models.AutoField(primary_key=True, serialize=False),
                ),
                (
                    "leagueuser",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="league.leagueuser",
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="tournament.team",
                    ),
                ),
            ],
            options={
                "db_table": "app_team_league_users",
                "abstract": False,
                "base_manager_name": "objects",
                "default_manager_name": "objects",
                "unique_together": {("team", "leagueuser")},
            },
        ),
        migrations.AlterField(
            model_name="team",
            name="league_users",
            field=tournament.fields.RecordedRosterManyToManyField(
                blank=True,
                help_text="Team members as LeagueUser (for org-scoped MMR)",
                related_name="teams",
                through="tournament.TeamLeagueUser",
                to="league.leagueuser",
            ),
        ),
        migrations.CreateModel(
            name="TeamLeftMember",
            fields=[
                (
                    "id",
                    models.AutoField(primary_key=True, serialize=False),
                ),
                (
                    "customuser",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="tournament.team",
                    ),
                ),
            ],
            options={
                "db_table": "app_team_left_members",
                "abstract": False,
                "base_manager_name": "objects",
                "default_manager_name": "objects",
                "unique_together": {("team", "customuser")},
            },
        ),
        migrations.AlterField(
            model_name="team",
            name="left_members",
            field=tournament.fields.RecordedRosterManyToManyField(
                blank=True,
                related_name="teams_as_left",
                through="tournament.TeamLeftMember",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name="TeamMember",
            fields=[
                (
                    "id",
                    models.AutoField(primary_key=True, serialize=False),
                ),
                (
                    "customuser",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "team",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="tournament.team",
                    ),
                ),
            ],
            options={
                "db_table": "app_team_members",
                "abstract": False,
                "base_manager_name": "objects",
                "default_manager_name": "objects",
                "unique_together": {("team", "customuser")},
            },
        ),
        migrations.AlterField(
            model_name="team",
            name="members",
            field=tournament.fields.RecordedRosterManyToManyField(
                blank=True,
                related_name="teams_as_member",
                through="tournament.TeamMember",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterModelOptions(
            name="team",
            options={
                "base_manager_name": "objects",
                "default_manager_name": "objects",
            },
        ),
        migrations.AlterField(
            model_name="tournament",
            name="users",
            field=tournament.fields.RecordedRosterManyToManyField(
                related_name="tournaments",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
                ],
            database_operations=[],
        )
    ]
