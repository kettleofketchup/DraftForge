# Where RSVP code lives

New signup code goes in `events/signups/`; add a module rather than growing a
catch-all. This is a package inside the existing `events` Django app, not a new
app: table names, app labels, cacheops keys and migration state are unchanged.
Paths below are relative to `backend/`.

## Signup domain

This table repeats the module map in `events/signups/__init__.py`. Keep both in
step when adding or changing a module. The package initializer contains only that
docstring; import each service from its defining module, not through a facade.

| Module in `events/signups/` | Responsibility |
|---|---|
| `admission.py` | the single self-serve admission choke point (`admit_signup`, `decide_signup`, `SignupRefused`); see [Signup admission](../features/events/signup-admission.md). |
| `capacity.py` | seat counts and the event row lock. |
| `creation.py` | MAIN/Maybe mutation leaves under the caller's event lock. |
| `gates.py` | read-only event state/flag gates and reason construction. |
| `history.py` | signup history reduction and cursors. |
| `input.py` | the profile fields a signup form writes (web and Discord). |
| `ledger.py` | signup actors and writes, live/snapshot event resolution, and retention orchestration. |
| `lifecycle.py` | sign up, tentative, decline, staff add, approve, reject, confirm, unconfirm and withdraw. |
| `line.py` | the signup line (order, waitlist rank, place restore). |
| `line_backfill.py` | line backfill and waitlist realignment for migrations and commands. |
| `merge.py` | merging one user's signups into another's. |
| `overrides.py` | staff overrides and staff reasons. |
| `recording.py` | how a signup step is written to the ledger. |
| `records.py` | organization-wide signup record reduction and CSV rows. |
| `views_records.py` | organization-wide ledger, records, and export endpoints. |
| `registration.py` | whether a user plays in an event (lobby access). |
| `reinstate.py` | restoring removed signups: rechecks admission while signups are open; delegates history-backed roll-call restores to void. |
| `reread.py` | cache-bypassing reads before a locked signup step. |
| `requirements.py` | requirement checks and a new signup's starting status. |
| `serializers.py` | the signup and signup history API serializers. |
| `transfer.py` | giving a signup place or swapping two held places atomically. |
| `views.py` | the signup viewset and the signup actions on events. |
| `void.py` | staff void of a withdrawal, restoring the recorded place. |
| `waitlist.py` | waitlist positions, promotion into free seats, and demotion. |
| `window.py` | which tournaments have user signups open. |
| `__init__.py` | Package map (this table), with no imports. |

## Signup-adjacent code

| Concern | Home and reason |
|---|---|
| Signup and ledger models | `events/models/signups.py`; Django still loads `events.models`. |
| Other event models | `events/models/config.py` (mixins/defaults), `discord.py` (Discord fields/validator), `event.py` (events/repeaters/teams/subscriptions), `ready_check.py` (ready checks/voice presence). |
| Eligibility engine | `events/eligibility/`; also used by org, user and tournament code. |
| Eligibility wire contract | `events/eligibility_contract/` (`reasons.py`, `schemas.py`): reason, fix and response types with no model imports, so the Discord bot, Celery workers and the Zod export (`just py::gen-signup-eligibility`) load it before Django apps are ready. Import from these defining modules; `events.eligibility` no longer re-exports them (only the legacy `Unmet` alias and `unmet_labels`, still sent as `unmet_labels`). `events/tests/test_eligibility_contract_imports.py` guards both. |
| Refusal fix routing | `events/eligibility/fixes.py`; attaches next-step fixes to reasons from event settings. |
| Tournament roster rules | `events/roster.py`; bridges signups and tournaments without importing signup services. |
| Reopening a closed event | `events/reopen.py`; changes event state. |
| When signups open | `events/signup_schedule.py`; event configuration. |
| Discord signup post lock/send | `events/signup_post_lock.py`, `events/signup_post_send.py`; transport coordination. |
| Ready check | `events/ready_check.py`, `events/ready_check_core.py`; a separate domain above signups. |
| Voice presence | `events/voice_presence.py`; a separate domain above signups. |

General event endpoints remain in `events/views/__init__.py`; signup and records
views stay in `events/signups/views.py` and `events/signups/views_records.py`,
not duplicate submodules of `events/views/`. Celery tasks keep their public
`events.tasks` names in `events/tasks/__init__.py`, with logging helpers in
`events/tasks/logging.py`.

## Other event services

| Concern | Home |
|---|---|
| Tournament sync and draft options | `events/tournament_sync.py` |
| Event cancellation and teardown | `events/event_lifecycle.py` |
| Lobby passwords | `events/lobby_password.py` |
| Repeaters and occurrences | `events/repeater.py` |

## Dependency direction

Arrows mean “imports or calls into”. Grouped leaf boxes keep the diagrams compact;
these show the layering, not every import. Layout and retirement guards live in
`events/tests/test_signups_layout.py` and `tests/test_app_boundaries.py`.

```mermaid
flowchart TD
    API["signups.views / signups.serializers"] --> Mutations["Signup mutations"]
    Orchestration["Event orchestration"] --> Leaves["Signup recording and reads"]
    Mutations --> Leaves
    Leaves --> Data["Ledger, line, capacity and models"]
    Mutations --> Roster["events.roster"]
```

### Signup mutations and leaf modules

```mermaid
flowchart TD
    Lifecycle["lifecycle"] --> Creation["creation"]
    Lifecycle --> Admission["admission"]
    Admission --> Gates["gates"]
    Discord["Discord gate presentation"] --> Gates
    Creation --> Waitlist["waitlist"]
    Lifecycle --> Waitlist
    Lifecycle --> Reinstate["reinstate"]
    Lifecycle --> Requirements["requirements / eligibility"]
    Reinstate --> Void["void"]
    Void --> Waitlist
    Waitlist --> Recording["recording / reread"]
    Recording --> Leaves["ledger / line / capacity"]
    Waitlist --> Roster["events.roster"]
    Lifecycle --> Roster
    Merge["merge"] --> Waitlist
    Merge --> Leaves
```

`lifecycle` keeps public wrappers and staff authorization, including existing
admission, duplicate and eligibility decisions. `creation` accepts an already
locked event and an existing row (or explicit `None`) in an active transaction;
MAIN also receives the evaluated result. These leaves neither acquire the initial
event lock nor evaluate eligibility or public admission. They own status writes,
line restamping, ledger entries, roster changes, waitlist promotion and deferred
notifications, with cache invalidation registered before notification. Waitlist
promotion retains its existing locking and re-evaluation protocol.

`gates` owns read-only event state/flag presentation and structured event reasons.
Discord's eager gate consumers import it directly, not `admission`, so creation's
Discord dependency cannot cycle back into admission. Admission retains its legacy
gate aliases. `creation` imports neither `lifecycle` nor `admission`.

While signups are open, `reinstate` rechecks current admission and preserves a
recorded line place where capacity permits. During roll call it delegates to
`void` when recorded history and capacity allow it. `void` also uses
`recording`, `reread`, `roster`, `overrides`, `ledger` and `line`. `merge` depends on
`waitlist`, `ledger`, `line` and `capacity`. `input` uses the eligibility engine and
must not import `events.discord`; `registration` reads constants and models.

#### Staff placement

`events/rosters/staff.py` `staff_place()` is the single core for staff placement
(RS-23, RS-38). It locks the event, resolves the target roster, plans the outcome,
collects eligibility and seating violations (`events/rosters/violations.py`), resolves
them under the org's `staff_override_policy`, writes the row and records one ledger
entry. Who delegates to it:

| Caller | How |
|---|---|
| `signups.views` `place/` | `staff_place(action=STAFF_PLACED)` with the request's target |
| `lifecycle.approve_signup` | `staff_place(action=APPROVED, require_open_seat=True, eligibility="none", check_state=False)`; the MMR edit runs in the same transaction |
| `views.rosters` seat `grant/`, `rosters.seats.grant_seat` | `staff_place(list="seat", action=SEAT_GRANTED)` |
| `lifecycle.staff_add_signup` | keeps engine placement; `_placement_overrides` uses `collect_violations(eligibility="new")` |

`staff.py` imports `rosters.seat_grant` (seat writes and refusal messages), not
`rosters.seats`, and owns `NOT_SORTED_MESSAGE` and `NO_OPEN_SEAT_MESSAGE`, which
`lifecycle` re-exports. This keeps `lifecycle → staff` free of cycles. The view
gathers Discord facts (`membership_facts`, `seat_role_ids`) before the lock. See
[Staff overrides](../development/staff-overrides.md#staff-placement) for the outcome
table and the codes.

### Event orchestration

```mermaid
flowchart TD
    Repeater["repeater"] --> Sync["tournament_sync"]
    Repeater --> Lifecycle["event_lifecycle"]
    Repeater --> Password["lobby_password"]
    Sync --> Password
    Sync --> Recording["signups.recording"]
    Lifecycle --> Recording
    Lifecycle --> Reread["signups.reread"]
```

`event_lifecycle` also uses `ready_check_core` and `events.tasks`;
`tournament_sync` also uses `roster`, `lobby_password`, `reopen` and
`ready_check_core`. `repeater` also uses `signup_schedule` and `events.discord`.
`lobby_password` uses `lobby.passwords` and models.

No signup service imports `events.views`, `events.serializers`,
`events.tournament_sync`, `events.event_lifecycle`, `events.repeater` or
`events.lobby_password`. The signup view and serializer modules may import the
services they call, but never the parent event views or serializers.
`events/roster.py` imports no `events.signups` module. Ready check and voice
presence sit above the signup package and import from it.

For actor threading, ledger writes and staff reasons, see the
[signup ledger developer guide](../features/events/signup-ledger.md#for-developers).
