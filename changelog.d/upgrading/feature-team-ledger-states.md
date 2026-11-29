Recorded team states need a one-time baseline, and `just dev::release` now runs it.
After it stops the release stack and migrates, it runs
`just db::baseline-team-states release --batch-size 100` before starting the stack, so
no backend, Celery or Discord bot process can change a team while it runs. The deploy
prints the summary and stops, with the stack down, unless it reports `uncaptured=0`; fix
the cause and rerun `just dev::release`. The baseline skips teams already recorded, so
it is safe on every deploy. Draft rounds and games played before the baseline stay
marked as unavailable; nothing is backfilled. The new history tables are protected by
SQLite triggers, and `manage.py check --deploy` fails (`tournament.E001`) on other
databases. Rolling back to an earlier release leaves a gap in recorded history. See
`docs/development/team-state-rollout.md`.
