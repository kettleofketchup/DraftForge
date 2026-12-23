from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.models import OuterRef, Subquery

# Frozen copies: the migration must not follow later constant changes.
MAIN_KEY = "main"
MAIN_NAME = "Main"
MAIN_STATUSES = ("rsvp", "pending_approval", "approved", "confirmed")
FILL_STATUSES = ("waitlisted",)
MAYBE_STATUSES = ("tentative",)
BATCH = 500


def create_default_rosters(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    db = schema_editor.connection.alias
    event_model = apps.get_model("events", "Event")
    roster_model = apps.get_model("events", "EventRoster")
    signup_model = apps.get_model("events", "EventSignup")

    with_roster = roster_model.objects.using(db).values("event_id")
    missing = (
        event_model.objects.using(db)
        .exclude(pk__in=with_roster)
        .values_list("pk", "max_players")
        .order_by("pk")
    )
    roster_model.objects.using(db).bulk_create(
        (
            roster_model(
                event_id=pk,
                key=MAIN_KEY,
                name=MAIN_NAME,
                order=0,
                capacity=max_players,
                gates=[],
            )
            for pk, max_players in missing.iterator(chunk_size=BATCH)
        ),
        batch_size=BATCH,
    )

    main_roster = Subquery(
        roster_model.objects.using(db)
        .filter(event_id=OuterRef("event_id"), key=MAIN_KEY)
        .values("pk")[:1]
    )
    unplaced = signup_model.objects.using(db).filter(roster__isnull=True)
    unplaced.filter(status__in=MAIN_STATUSES).update(
        roster=main_roster, placement="main", fill_tier=None
    )
    # waitlist_position is untouched, so the waitlist order survives.
    unplaced.filter(status__in=FILL_STATUSES).update(
        roster=main_roster, placement="fill", fill_tier=0
    )
    unplaced.filter(status__in=MAYBE_STATUSES).update(
        placement="none", commitment="maybe"
    )


def drop_default_rosters(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    db = schema_editor.connection.alias
    apps.get_model("events", "EventSignup").objects.using(db).update(
        roster=None, placement="none", fill_tier=None
    )
    apps.get_model("events", "EventRoster").objects.using(db).all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0056_rosters"),
    ]

    operations = [
        migrations.RunPython(create_default_rosters, drop_default_rosters),
    ]
