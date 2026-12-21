from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("notifications", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="messagedelivery",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("sent", "Sent"),
                    ("failed", "Failed"),
                    ("suppressed_opt_out", "Suppressed (opted out)"),
                    ("skipped_no_discord", "Skipped (no Discord)"),
                    ("skipped_test", "Skipped (test mode)"),
                    ("ephemeral_fallback", "Ephemeral fallback"),
                    ("ephemeral_opted_out", "Ephemeral (opted out)"),
                    ("unknown", "Unknown (send interrupted)"),
                ],
                default="pending",
                max_length=24,
            ),
        ),
    ]
