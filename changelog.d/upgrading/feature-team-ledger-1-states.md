The new team history tables are protected by SQLite triggers, and
`manage.py check --deploy` fails (`tournament.E001`) on other databases. Rolling back to
an earlier release leaves a gap in recorded history.
