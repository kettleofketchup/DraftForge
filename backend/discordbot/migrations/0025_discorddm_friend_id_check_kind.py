from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("discordbot", "0024_discorddm_kind_profile_reminder"),
    ]

    operations = [
        migrations.AlterField(
            model_name="discorddm",
            name="kind",
            field=models.CharField(
                choices=[
                    ("signup_reminder", "Signup Reminder"),
                    ("tournament_draft_link", "Tournament Draft Link"),
                    ("tournament_herodraft_link", "Tournament Herodraft Link"),
                    ("lobby_info", "Lobby Info"),
                    ("signup_confirmation", "Signup Confirmation"),
                    ("leadership_review", "Leadership Review"),
                    ("test_notification", "Test Notification"),
                    ("profile_reminder", "Profile Reminder"),
                    ("friend_id_check", "Friend Id Check"),
                ],
                max_length=32,
            ),
        ),
    ]
