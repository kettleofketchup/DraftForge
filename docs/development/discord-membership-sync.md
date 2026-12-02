# Operating Discord Membership Sync

For administrator controls and membership semantics, see the
[live membership sync guide](../features/discord-membership-sync.md). This runbook
covers the inbound membership feed and reconciliation worker, not outbound
Discord server-role management or nickname-only synchronization.

## Prerequisites and rollout

1. Deploy the membership schema migrations and compatible backend, bot and worker
   code with sync **disabled by default**. No migration opts organizations in.
2. Ensure the configured bot belongs to each linked guild. Enable the privileged
   **Server Members Intent** in the Discord Developer Portal and in the bot's gateway
   intents. Complete any Discord-required approval for that intent before rollout.
3. Verify the bot gateway connection, Celery worker and beat, and authenticated
   bot/worker-to-backend internal API connectivity. The internal API requires the
   configured service credentials and allowed source IP; ordinary browser sessions
   are not worker credentials. Do not put credentials into logs or support reports.
4. Let an organization admin review the enable confirmation before opting in.
   Existing Discord-linked members absent from the guild can be deactivated during
   the first repair. Owners/admins remain protected; unlinked profiles are unchanged.

Imported Discord profiles do not acquire passwords, social-auth links or sessions.
Identity resolution reuses Discord IDs and respects existing account claim/link rules.

!!! warning "Test without real Discord mutations"
    Use synthetic gateway observations and mocked REST responses in isolated tests.
    Do not verify departure handling by enabling sync against a production organization
    or a real Discord server. The membership task is disabled in `TEST` mode; dedicated
    test-only observation endpoints exercise the production check/fence services.

## Source ownership and availability

The gateway feed claims a backend-issued source epoch and owner token per guild on
ready/reconnect or guild availability, and also when joining a guild. A single live
owner holds the source. Heartbeats run every **30 seconds**, extending a **90-second**
availability/ownership lease only while the gateway is connected and the guild available.

Disconnect, guild unavailability/removal and shutdown invalidate the source as best
effort. Lease expiry is the fallback if that notification cannot reach the backend.
Retirement is terminal for that epoch: an old heartbeat cannot revive it. A replacement
must acquire a new epoch after release or expiry, rather than overwrite a live owner.
Reconnect schedules a complete repair.

Member-join and raw-remove hints coalesce by guild/member; bots are excluded. A hint
advances the source observation revision and triggers a **fresh REST check**, not a
trusted instruction to remove a member. This also handles uncached removals and bans.
A delayed remove hint after a rejoin checks the person's current presence.

The feed bounds queued hint deliveries at 512 (`HINT_QUEUE_MAX`) and retries
transient internal errors. A hint dropped on overflow, or rejected by the backend while
the guild is connected, sets `hints_dropped` on the guild's next heartbeat. An accepted
heartbeat with that flag advances the source revision (stale in-flight runs), marks each
synced organization `degraded` with `repair_incomplete` and makes a repair due now. A
retired or superseded epoch's heartbeat is rejected and changes nothing. The flag stays
set until a heartbeat carrying it is accepted. Periodic repair still recovers missed
events; the in-memory queue is not the authority.

## Dispatcher, repair and budgets

Both full and lightweight Celery apps register
`discordbot.membership_tasks.dispatch_membership_sync`. Beat dispatches it every
**60 seconds**, with a **60-second task expiry**. Initial/reconnect work is scheduled
immediately; routine full repair is due every **900 seconds** with **60-second jitter**.
That is a scheduling target, not an instantaneous consistency guarantee.

The Django-free worker calls the authenticated internal API; Django performs fenced
membership mutations. Compatible claims can share one guild fetch, but configuration,
source revision and leases are revalidated before applying each organization's work.
No database transaction is held open while calling Discord.

Current bounds are defined in `backend/discordbot/membership_limits.py`:

| Work | Bound |
|---|---|
| Due organizations claimed per dispatch | 10 |
| REST roster page | 1,000 raw members |
| Roster fetch | 100 pages, 100,000 raw members, 240 seconds total |
| REST page timeout | At most 10 seconds, limited by remaining fetch budget |
| Internal staged page / request body | 250 members / 512 KiB |
| Individual member checks | Batches of 25, concurrency 2 |
| Check result window | 30 seconds from claim |
| Renewable run lease / run expiry | 90 seconds / 600 seconds |
| Celery soft / hard time limit | 300 / 360 seconds |
| Retry backoff | 30 seconds up to 900 seconds |
| Completed/expired staging retention | 3,600 seconds |
| Manual reconciliation cooldown | 60 seconds, independent of automatic due time |

Strict fetching bypasses nickname/member caches. It verifies bot identity and guild
access, validates every page (including bot records), rejects duplicates and cursor
regressions, and requires the requesting bot to appear in the complete roster. A
bot-only guild can validly contain zero humans; an empty or failed fetch is not proof
that all humans left. Exceeding a completeness budget yields `repair_incomplete`, not
a truncated destructive reconcile. Change budgets only alongside matching validation
limits and regression tests.

Discord rate limits remain authoritative. A roster request permits one bounded 429
retry only when Retry-After is finite, nonnegative and at most 10 seconds; subsequent
rate limiting pauses the run. Do not work around limits by repeatedly clicking
**Reconcile now** or launching extra workers.

Absence from a valid roster produces candidates, not removals. A fresh member GET must
return Discord **Unknown Member** (`404`, code `10007`), with guild/bot access verified
after claim for that result batch. Unknown Guild, generic 404, authentication/access
failure, timeout, invalid data and 429 mean unavailable, never absent. Unavailable
results cannot deactivate memberships.

## Database fence and stale work

All membership mutations use the organization fence in
`backend/org/discord_sync/fence.py`, with uncached configuration, identity and protected
role reads. Generation, guild, source epoch/revision, lease and the person's current
Discord identity must still match at mutation time. Disable or guild changes invalidate
old work, including a switch away and back to the same guild.

**SQLite requires a write reservation before decision reads.** `select_for_update()`
alone is not a SQLite lock. The transaction/fence write serializes decisions; lock
contention has bounded retry and surfaces `FenceBusy` rather than applying an unfenced
change. Preserve this contract in configuration writes, admin/ownership changes,
identity merges and grants. Do not replace it with a cache lock or direct SQL updates
to `OrgUser.is_active`. Concurrency regression tests must exercise real transactions.

A repair commits bounded batches. If interrupted, already committed observations
remain; staging alone has no membership effects. Renewable leases and phase cursors
allow validated resumption, while expired snapshots must be fetched again. The run is
not complete until all phases finish.

## Health and troubleshooting

Status is derived from stored progress **and current availability**, not only the
last success. An expired source yields `source_stale`; an attempt older than two repair
intervals (30 minutes), or missing worker progress after initial pending work, yields
`worker_stale`. An old success cannot keep a dead source healthy. A newly queued repair
may initially show pending while waiting for source/worker processing.

See the [state and reason table](../features/discord-membership-sync.md#health-and-repair)
for the full list. Start diagnosis with these checks:

1. Confirm the saved guild and enabled state; unsaved server edits do not retarget a run.
2. Check bot membership, intent and gateway availability for source/access reasons.
3. Check beat schedule, worker registration, task expiry and internal authentication/IP
   allowlisting for worker reasons. Do not disable authentication to debug delivery.
4. Compare last attempt/success, current run and summary. A failed or incomplete repair
   can have earlier valid committed batches; it is not an atomic rollback.
5. Resolve the cause, then request one repair or allow automatic retry. Never mark a
   source available manually or convert an unavailable fetch to an empty roster.

Structured logs use **`system=discord subsystem=members`**. Events include source
claims/conflicts/retirement, rejected heartbeat/hint ownership, repair failures and
dispatch completion. Correlate the fields present on each event: `guild_id`, `org_id`,
`run_id`, `generation`, `epoch`, `revision`, `reason` and `outcome`. Dispatch summaries
include `claimed`, `finished`, `failed`, `checks` and `budget_exhausted`. Credentials,
owner/lease tokens and full member payloads must not be logged.

Organization audit entries record enable/disable, addition, reactivation, departure
and failure. Automated membership changes have no human actor; departure details
include generation/run context and revoked scoped roles.

## Disable and rollback

Disable through the organization's Discord settings before rolling back automation.
This invalidates current work and stops new automated membership mutations. Clearing
the linked guild also disables sync. **Neither action resurrects memberships or
restores revoked staff/promoter roles.** If restoration is required, review affected
members and use explicit manual reactivation with sync disabled; re-grant revoked
roles only after review. Retained league/operator assignments can become effective
again on reactivation.

Keep retained membership state, historical data and schema while deployed code depends
on them. Do not drop these migrations or return to code that treats inactive rows as
current members without a reviewed compatibility/data plan. Pause the producer/worker
only after configuration has been disabled; stopping a process alone is not a durable
organization-level opt-out.
