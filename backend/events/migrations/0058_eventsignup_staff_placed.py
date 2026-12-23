from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0057_rosters_data"),
    ]

    operations = [
        migrations.AddField(
            model_name="eventsignup",
            name="staff_placed",
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
