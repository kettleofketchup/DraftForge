from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

PLAYERS_PER_TEAM = 5
CAPPED_MODELS = ("Season", "Division")


def average_to_total(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for name in CAPPED_MODELS:
        model = apps.get_model("seasons", name)
        for row in model.objects.filter(mmr_cap__isnull=False):
            row.team_mmr_total_cap = row.mmr_cap * PLAYERS_PER_TEAM
            row.save(update_fields=["team_mmr_total_cap"])


def total_to_average(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for name in CAPPED_MODELS:
        model = apps.get_model("seasons", name)
        for row in model.objects.filter(team_mmr_total_cap__isnull=False):
            row.mmr_cap = max(1, -(-row.team_mmr_total_cap // PLAYERS_PER_TEAM))
            row.save(update_fields=["mmr_cap"])


class Migration(migrations.Migration):
    dependencies = [
        ("seasons", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="season",
            name="team_mmr_total_cap",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="season",
            name="player_mmr_cap",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="division",
            name="team_mmr_total_cap",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="division",
            name="player_mmr_cap",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(average_to_total, total_to_average),
        migrations.RemoveField(
            model_name="season",
            name="mmr_cap",
        ),
        migrations.RemoveField(
            model_name="division",
            name="mmr_cap",
        ),
        migrations.AlterField(
            model_name="seasonlog",
            name="action",
            field=models.CharField(
                choices=[('season_created', 'Season created'), ('season_updated', 'Season updated'), ('season_deleted', 'Season deleted'), ('season_transition', 'Season transition'), ('division_created', 'Division created'), ('division_updated', 'Division updated'), ('division_deleted', 'Division deleted'), ('team_registered', 'Team registered'), ('team_renamed', 'Team renamed'), ('team_decision', 'Team decision'), ('team_division_changed', 'Team division changed'), ('team_withdrawn', 'Team withdrawn'), ('member_added', 'Member added'), ('member_removed', 'Member removed'), ('member_role_changed', 'Member role changed'), ('member_left', 'Member left'), ('captain_transferred', 'Captain transferred'), ('schedule_generated', 'Schedule generated'), ('match_reported', 'Match reported'), ('report_responded', 'Report responded'), ('match_confirmed', 'Match confirmed'), ('report_rejected', 'Report rejected'), ('match_result', 'Match result'), ('match_corrected', 'Match corrected'), ('match_cancelled', 'Match cancelled'), ('match_scheduled', 'Match scheduled'), ('reschedule_proposed', 'Reschedule proposed'), ('reschedule_responded', 'Reschedule responded'), ('reschedule_withdrawn', 'Reschedule withdrawn'), ('playoffs_generated', 'Playoffs generated'), ('identity_merged', 'Identity merged'), ('identity_forgotten', 'Identity forgotten'), ('mmr_cap_refused', 'MMR cap refused')],
                max_length=50,
            ),
        ),
    ]
