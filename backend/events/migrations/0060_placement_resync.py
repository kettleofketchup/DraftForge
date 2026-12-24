from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.models import OuterRef, Q, Subquery

# Frozen copies: the migration must not follow later constant changes.
SEATED = ("rsvp", "pending_approval", "approved", "confirmed")
HELD = ("awaiting_sort", "out_of_range")


def resync_placements(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Rows written between 0057 and the placement engine kept a stale placement."""
    db = schema_editor.connection.alias
    roster_model = apps.get_model("events", "EventRoster")
    signup_model = apps.get_model("events", "EventSignup")
    first_roster = Subquery(
        roster_model.objects.using(db)
        .filter(event_id=OuterRef("event_id"))
        .order_by("order", "pk")
        .values("pk")[:1]
    )
    rows = signup_model.objects.using(db)
    rows.filter(status__in=SEATED, roster__isnull=True).update(
        roster=first_roster, placement="main", fill_tier=None
    )
    rows.filter(status__in=SEATED).exclude(placement="main").update(
        placement="main", fill_tier=None
    )
    rows.filter(status="waitlisted", roster__isnull=True).exclude(
        placement__in=HELD
    ).update(roster=first_roster, placement="fill", fill_tier=0)
    rows.filter(status="waitlisted").exclude(
        Q(placement="fill") | Q(placement__in=HELD)
    ).update(placement="fill", fill_tier=0)
    rows.exclude(status__in=(*SEATED, "waitlisted")).exclude(
        roster__isnull=True, placement="none"
    ).update(roster=None, placement="none", fill_tier=None, placed_at=None)


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0059_eventsignup_staff_placed"),
    ]

    operations = [
        migrations.RunPython(resync_placements, migrations.RunPython.noop),
    ]
