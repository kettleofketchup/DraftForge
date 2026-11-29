Recorded team states need a one-time baseline. Stop the backend, Celery and the Discord
bot, apply the migrations, then run:

```bash
just db::baseline-team-states prod --batch-size 100
```

Check that its summary line reports `uncaptured=0`, then start the services again. The
command can be re-run safely if it is interrupted. Draft rounds and games played before
the baseline stay marked as unavailable; nothing is backfilled. The new history tables
are protected by SQLite triggers, and `manage.py check --deploy` fails
(`tournament.E001`) on other databases. Rolling back to an earlier release leaves a gap
in recorded history. See `docs/development/team-state-rollout.md`.
