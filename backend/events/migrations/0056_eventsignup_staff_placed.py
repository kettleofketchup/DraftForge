from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0055_proof_requirements"),
    ]

    operations = [
        migrations.AddField(
            model_name="eventsignup",
            name="staff_placed",
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
