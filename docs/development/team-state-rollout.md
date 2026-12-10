# Recorded Team States: Rollout and Maintenance

Every change to a team now writes an immutable **team state**: a numbered, read-only copy
of the team's name, captain, deputy, roster, draft order, points, placement and draft MMR.
Draft history checkpoints and game lineups point at these states, so a past pick or a
played game keeps the teams it had at the time. This page covers what operators need to
know to deploy it and keep it healthy. The user-facing behaviour is in
[Managing a Team](../features/team-management.md#recorded-team-states),
[Draft history](../features/draft.md#draft-history) and
[Game lineups](../features/bracket.md#game-lineups).

## What is stored

| Table | App | Written when |
|-------|-----|--------------|
| `TeamState` | tournament | A team is created, changed or deleted, or the baseline command runs |
| `DraftHistoryRun` | draft | A draft is initialised, restarted, or first touched after rollout |
| `DraftCheckpoint` | draft | Draft initialised, pick committed, undone, skipped by timeout, roster rebuilt |
| `GameLineupRevision` | tournament | A lineup is locked or corrected, or a game starts or finishes without one |

`TeamLog` rows gain `before_state` and `after_state` links. A team's deletion row links
its last state and has no after state.

States store user **IDs**, not profiles. Names and avatars are read from the current user
when a state is shown, so a renamed person shows their new name and a deleted account
shows as `Player #ID`. The draft MMR in a state is the organization MMR the draft used,
frozen when the state was recorded.

A state is an observation made at its `recorded_at`. It says nothing about what the team
looked like before that time.

## Immutability

Rows in these four tables are never updated or deleted by the application:

- Model `save()` and `delete()` and the querysets' `update()`, `bulk_update()` and
  `delete()` raise.
- SQLite triggers reject `UPDATE` and `DELETE` on the tables, so raw SQL and the Django
  admin cannot change them either. The admin pages are read-only.
- `python manage.py check --deploy` fails with `tournament.E001` on any database other
  than SQLite. A different database needs equivalent triggers before it can be used.

Two consequences for maintenance:

- **No web or admin repair.** Fixing or purging a stored state (for example a legal
  erasure request) needs a separately reviewed data migration that drops the triggers,
  makes the change and restores them in one migration. Deleting a user removes their
  name and avatar from every view but keeps their ID in recorded rosters.
- **Tests.** Test databases are reset by the test runner, which drops and restores the
  triggers around `TransactionTestCase` teardown (`backend/tests/immutable_history.py`).
  Do not add a runtime switch to disable them.

## Deploying

The schema migrations only create tables, columns and triggers. They do not record any
state. The baseline command records the first state for every existing team, and it
must run while nothing can change a team.

`just dev::release` does this. After it stops the release stack and migrates, and before
it starts the stack again, it runs:

```bash
just db::baseline-team-states release --batch-size 100
```

So the backend, Celery worker and beat, and the Discord bot are all down while the
baseline runs. The command records a `rollout_baseline` state for each team that has
none yet, one team per transaction. Teams that already have a state are left alone, so
it runs on every deploy and does nothing once all teams are recorded. The deploy prints
its summary:

```text
started_at=2026-11-28T18:00:01+00:00 finished_at=2026-11-28T18:00:09+00:00 teams=412 baselined=412 already_recorded=0 vanished=0 uncaptured=0
No history before each state's recorded_at is covered; draft rounds and games played earlier stay unavailable.
```

If the command fails, or the summary does not report `uncaptured=0`, the deploy stops
with the release stack down, as it does when a migration fails. Fix the cause and run
`just dev::release` again.

On the first deploy with this feature, keep the `started_at` timestamp from the summary:
it is the earliest moment for which recorded history exists.

### Interrupted baseline

If the command fails it stops with `Baseline stopped at team N after M new states;
re-run to resume.` Teams already baselined keep their state. Fix the cause and run
`just dev::release` again; the baseline skips them.

## What stays unavailable

Nothing recorded before the baseline is invented afterwards:

- Draft rounds picked before rollout show the heading "Historical team state
  unavailable". A draft that was running during the deploy gets a `resumed_at_rollout`
  run at its next pick, undo, skip or rebuild, and only later picks have checkpoints.
- Games that were live or completed before rollout have lineup status
  `unknown_pre_rollout`. They show the current teams labelled **Current teams** until
  staff record a lineup with a correction. Pending games are live previews and lock
  normally.
- Team history rows written before rollout show **No addressable state recorded**.

## Rolling back

Rolling back to a release without this feature leaves the tables in place, but team
changes made while the old release runs are not recorded. History then has a gap that
cannot be filled in. When this feature is deployed again, the baseline command only
covers teams that never had a state. A team changed during the gap gets a new state
(`capture_refresh`) the next time it changes or a pick or lineup lock captures it; that
state is dated when it is recorded, not when the change happened. Do not describe
history across a rollback as continuous.

## Growth

Every team change adds a state, every pick adds a checkpoint, and every lock or
correction adds a lineup revision. There is no automatic pruning. History reads are
paginated (25 per page, at most 100) and load states and people in batches, so read
cost does not grow with the size of the archive.
