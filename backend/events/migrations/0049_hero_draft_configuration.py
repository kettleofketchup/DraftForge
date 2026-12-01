from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0048_signupledgerentry_ledger_org_event_idx"),
    ]

    operations = [
        migrations.AddField(
            model_name="event",
            name="hero_draft_config",
            field=models.JSONField(blank=True, default=None, null=True),
        ),
        migrations.AddField(
            model_name="eventrepeater",
            name="hero_draft_config",
            field=models.JSONField(blank=True, default=None, null=True),
        ),
        migrations.AddField(
            model_name="orgeventdefaults",
            name="hero_draft_config",
            field=models.JSONField(blank=True, default=None, null=True),
        ),
    ]
