# Rosters

An event can seat members on several independent rosters, each with its own capacity,
skill gates and special seats. This page describes the data model and the placement
engine that seats members on them. One roster without gates (the default) seats members
exactly as `max_players` and the waiting list always have.

## Member wording: intent and status

What a member said (their intent) and where the engine put them (their status) are
shown separately everywhere members and staff read them. Code and API names stay as
they are; only the words differ.

| In code | Members and staff see | Meaning |
|---|---|---|
| commitment `main` | **Sign Up** (button), "Signed up" | Can make it and plans to |
| commitment `maybe` | **Maybe** (button, badge and tab; never "Tentative") | Not sure they can make it, but wants to |
| a seat-holding status | the status badge (RSVP, Approved, Confirmed) | Has a seat |
| placement `fill` | **Waitlisted**, `#N` and **Tier N** | On the waitlist; the tier is how many steps outside the skill range |
| placement `awaiting_sort` | **Awaiting roster** | Fits more than one roster; waits for staff |
| placement `out_of_range` | **Outside skill range** | Outside every roster's range; only staff seat them |

The engine's "fill list" is the **waitlist** in every member-facing string. A waitlist is
always a status, never something a member picks. Maybe and Waitlist never stand in for
each other: Maybe is what a member said, the Waitlist is where someone waits for a seat.
A Maybe with `maybe_placement=separate` is listed under **Maybe**, not on the waitlist;
with `fill_list` they are on the waitlist with a **Maybe** badge. The roster board's badges carry a
tooltip with the meaning above (`frontend/app/components/events/waitlistOrder.ts`).

## Roster template

Events, series and org defaults carry a `roster_template` (JSON, validated by the pydantic
`RosterTemplate` in `backend/events/rosters/schemas.py`). Null means one roster, key `main`,
named "Main", with capacity `max_players` and no gates or seats. That is today's behaviour.

```json
{
  "rosters": [
    {
      "key": "high",
      "name": "High",
      "capacity": 10,
      "gates": [
        {"metric": "dota_mmr_verified", "unit": "mmr", "min": 4000, "max": null,
         "band_size": 500, "band_count": 2, "on_missing": "out_of_range"}
      ],
      "special_seats": [{"kind": "captain", "count": 2}]
    }
  ]
}
```

| Rule | Error |
|---|---|
| 1 to 8 rosters, keys unique, lowercase slug (`a-z0-9_-`, up to 32) | field error on `roster_template` |
| `capacity` at least 1 | |
| A gate sets `min` or `max` (or both, with `min <= max`); `band_size > 0`; `band_count >= 0` | |
| `on_missing` is `out_of_range` or `last_tier` | |
| Seat `kind` is `reserved`, `captain` or `priority`; `count >= 1` | `held` seats are made by staff, never by a template |
| A `priority` seat needs a Discord `role_id`; only `priority` seats may use `fill_mode=auto_role` | |
| The seats of a roster add up to no more than its capacity | "Special seats (N) exceed capacity (C)." |

An invalid template is rejected with a 400 whose `roster_template` key lists each problem
with its location, for example `rosters.0: Special seats (4) exceed capacity (3).`
The frontend binding is generated: `just py::gen-event-rosters` writes
`frontend/app/components/events/rosters.generated.ts`.

The same mixin adds four settings. They are stored and copied through series like every
other event setting.

| Setting | Values (default first) | Used by |
|---|---|---|
| `maybe_placement` | `separate`, `fill_list` | Maybe RSVPs on the fill list (#521) |
| `multi_roster_fit` | `awaiting_sort`, `first_roster` | placement engine (#520) |
| `pre_cull_promotion` | `line_order`, `main_tier0_only` | placement engine (#520) |
| `allow_single_game_signups` | `false`, `true` | single-game signups |

## Configuring rosters

Staff edit the template and the four settings in the **Rosters** section of the event,
series and one-off event forms, and of the organization's **New Event Defaults**
(`frontend/app/components/events/RosterConfigSection.tsx`). A new event starts from the
org defaults; a one-off series event, like every generated one, starts from its series.

- **Single roster (max players)** keeps the template null and edits `max_players`.
- **Several rosters (skill ranges, special seats)** lists up to 8 rosters. Each has a name, a capacity, gates and
  special seats, and can be moved up or down or removed. Keys are made when a roster is
  added and never edited, because a renamed key would remove the roster and add a new one.
  Max players becomes read-only and is saved as the summed capacity.
- A gate picks its metric from `GET /api/events/gate-metrics/`; picking one fills a blank
  unit with the metric's default. It has min, max, **Tier width** (`band_size`),
  **Waitlist tiers** (`band_count`) and **Member has no value** (`on_missing`: *Outside
  the range (staff place them)* or *Last waitlist tier*). The help text works an
  example: min 4000, width 500, 2 tiers puts 3700 on tier 1, 3200 on tier 2 and 2900
  outside the range.
- A special seat has a kind (reserved, captain or priority role), a count, a label, a
  Discord role (required for priority seats), **Members who said Maybe can take it**,
  and for priority seats **Filled by** (*Staff grant it* or *Members with the role
  take it*).
- Below the rosters, under **Seats and the waitlist**, each setting is phrased as the
  staff decision, with help text and an example:

| Setting | Label | Options |
|---|---|---|
| `maybe_placement` | Where do Maybes go? | `separate`: *Under Maybe, not on the waitlist*; `fill_list`: *On the waitlist, marked Maybe* |
| `multi_roster_fit` (several rosters only) | When a member fits more than one roster | `awaiting_sort`: *Hold them until staff pick a roster*; `first_roster`: *Put them on the first roster they fit* |
| `pre_cull_promotion` | Who moves up when a seat opens | `line_order`: *Next in line, closest tier first (signed up or Maybe)*; `main_tier0_only`: *Only members who signed up (not Maybe) and fit every range* |
| `allow_single_game_signups` | Let members sign up for just one game | |

The settings search matches the new labels and the old ones ("fill list", "Maybe RSVPs
are listed", "open seats go to", "awaiting sort").

The form checks the same rules as the backend before saving, each at the field that
fixes it: a gate with no bound or min above max at its min, a priority seat without a
role at its role, and seats over capacity at the capacity. A 400 from the backend is
mapped the same way (`form/applyRosterTemplateErrors.ts`): `rosters.1: Special seats
(4) exceed capacity (3).` is shown under the second roster's capacity.

The event form warns that once the event has signups, added or removed rosters and
changed special seats are skipped (see below); the series form warns that upcoming
events with signups keep theirs.

## Event rosters

`materialize_rosters(event)` (`backend/events/rosters/materialize.py`) turns the template
into `EventRoster` rows, each with its `EventRosterSeat` rows. It runs when an event is
created (web, admin, series generation, one-off series events), when a series syncs its
upcoming events, and when an edit changes `roster_template` or `max_players`.

- Name, order, capacity and gates always follow the template, so a `max_players` edit keeps
  the default roster's capacity right.
- Adding or removing rosters and changing template seats happen on the first build, or
  while the event has no listed signups (none in line and none tied to a roster).
  Otherwise the change is skipped and `roster_sync_skipped` is logged
  (`system=events`, `subsystem=rosters`) with the skipped keys.
- Held seats are staff data: materialize never deletes them, nor a roster that holds one.

`ensure_rosters(event)` returns the rosters, building them first for an event created some
other way (a test fixture, a script).

`EventRoster.tournament` is null for "the event's tournament". It is set only when a roster
plays in its own tournament.

## Signup placement

`EventSignup` gains `roster`, `placement` (`main`, `fill`, `awaiting_sort`, `out_of_range`,
`none`), `fill_tier` (gate distance on the fill list, 0 inside every gate),
`placement_locked` (staff-placed; automatic re-placement leaves it alone), `forced` (seated
over capacity by staff), `priority_role_id` and `placed_at`. `commitment` (main or maybe)
already existed. A signup that moves to another event loses its roster and placement.

Migration `events` 0057 gives every existing event a `main` roster and maps each signup:

| Status | Placement |
|---|---|
| `rsvp`, `pending_approval`, `approved`, `confirmed` | `main` on the `main` roster |
| `waitlisted` | `fill`, tier 0 (the order stays in `waitlist_position`) |
| `tentative` | `none`, commitment `maybe` |
| `cancelled`, `rejected`, `dropped` | `none` |

Migration `events` 0060 applies the same mapping again to rows changed after 0057, and
the placement engine keeps placement current from then on.
`events.rosters.backfill.backfill_event_rosters` applies it to unplaced rows written
outside the engine (populate, fixtures, scripts).

## Placement engine

`backend/events/rosters/placement.py` decides where a Main signup goes and who fills a
free seat. Every write runs under the event row lock (`lock_event`).

### Gates and gate metrics

A gate measures one metric from the `GATE_METRICS` registry
(`backend/events/rosters/metrics.py`, listed by `GET /api/events/gate-metrics/`):

| Metric | Value |
|---|---|
| `dota_mmr_verified` | Org Dota MMR, only while the member's MMR is actively verified |
| `dota_mmr_reported` | Self-reported MMR on the member's Dota profile |
| `dota_mmr_effective` | Verified MMR, else reported |
| `dota_battle_cup_tier` | Battle cup tier on the Dota profile |
| `dota_medal_ordinal` | The medal's position in the medal table (Herald 1 is 1; a bare tier name counts as its first star) |

`gate_distance(gate, value)` (`rosters/gates.py`) is 0 inside `[min, max]`, otherwise
`ceil(outside / band_size)`, and none (out of range) past `band_count`. A missing value
is out of range, or on the last tier with `on_missing=last_tier`. A roster's distance is
the largest over its gates, so failing any one gate keeps a member off it (rule
every-gate). `classify(event, org_user)` returns the distance for each roster.

### Where a new signup goes

| Distances | Placement |
|---|---|
| One roster at 0 | That roster: main when a general seat is open, else its fill list at tier 0 |
| Several rosters at 0 | `awaiting_sort`, or the first of them with `multi_roster_fit=first_roster` |
| None at 0, one nearest at N | That roster's fill list at tier N |
| None at 0, nearest tied | `awaiting_sort` |
| Every roster out of range | `out_of_range` |

General capacity is the roster's capacity minus every special seat on it (reserved,
held, captain or priority, filled or not) minus the members seated outside special
seats. The default roster's capacity follows `max_players` (0 or empty is unlimited).
Late self sign-ups (during roll call or a running event) never take a seat directly.

Status stays the source of truth for holding a seat. A member holds one when their
status is RSVP, pending approval, approved or confirmed; the seat is on their roster, or
on the first roster for an unplaced row. Fill-list, awaiting-sort and out-of-range
members are all `waitlisted`. Only the fill list gets a `waitlist_position` and a
waitlist rank. Out-of-range members are left out of ready checks.

### Filling a seat

Every departure refills the event's rosters: a withdrawal, rejection or decline, a switch
to Maybe, a demotion, a ready-check drop, a merged duplicate, a void or a reinstatement.
`fill_open_seats(roster, phase=...)` takes the fill list in line order: fill tier first,
then the line, reordered by the org's standing tracks as before.

| `pre_cull_promotion` | Promoted before the cull |
|---|---|
| `line_order` | Anyone on the fill list, lowest tier first |
| `main_tier0_only` | Only Main RSVPs on tier 0 |

`phase="post_cull"` ignores the setting and fills by line order across tiers. Neither
phase touches `placement_locked`, awaiting-sort or out-of-range rows. A staff demotion
puts the member on the fill list locked, so they wait for staff while the freed seat
goes to the next member in line.

A member staff added over eligibility (`staff_placed`, see
[signup admission](signup-admission.md)) is placed like any Main signup: on a full
roster they join the fill list, and promotion seats them as approved without
re-checking eligibility. They are not `placement_locked`, so a refill still promotes
them in line order.

Approving a fill-list member needs an open general seat on their roster
("No open seat on this roster."). Awaiting-sort and out-of-range members must be placed
on a roster first.

Reinstating or voiding a removed Main signup seats it on the roster its gates pick, and
void's capacity check counts that roster. When the gates leave it awaiting sort (several
rosters at 0 under `awaiting_sort`) or out of range, it is waitlisted there for staff
instead. A reinstated Maybe stays a Maybe: on the waitlist with `fill_list`, under Maybe
(status `tentative`) with `separate`.

The engine logs `placement_decided`, `seat_promoted` and `seat_released`
(`system=events`, `subsystem=rosters`). It sends the `seat_assigned`, `signup_promoted`
and `seat_released` signals (`events/signals_rosters.py`) after commit.

### Maybe RSVPs (`maybe_placement`)

With `separate` (the default) a Maybe RSVP is `tentative`, off every list, and shown
under the **Maybe** tab. With `fill_list` (rule maybe-on-fill, `backend/events/rosters/maybe.py`)
it is a member in line:

| Action | Result |
|---|---|
| Maybe RSVP (web or Discord **Maybe** button) | `waitlisted`, commitment `maybe`, placed at its gate tier with no seat, even when one is open |
| Main to Maybe, holding a seat | Same row; the seat (and any special seat) is released and refilled by someone else |
| Main to Maybe, waitlisted | Same row; commitment flips, place in line and lock kept |
| Maybe to Main, waitlisted | Same row; placement runs again, so an open seat seats them |
| Maybe to Main, seated | Same row; commitment flips, seat kept |

Each switch is a `switched_commitment` ledger entry and restamps the line by the line
rules. Promotion treats a Maybe like any fill row under `line_order`; `main_tier0_only`
passes it over before the cull and the post-cull fill includes it. A promoted Maybe keeps
commitment `maybe`. A member restricted to Maybe-only RSVPs joins the fill list locked,
so only staff can seat them. `may_take_special_seat(signup, seat)` refuses a Maybe a
special seat unless the seat has `maybe_allowed` (rule maybe-no-special-seat).

The roster board's Waitlist track and the Discord waitlist mark Maybe rows (`Maybe` badge,
`*(Maybe)*` or `*(tier 1, Maybe)*`), and the Maybe tab and field are left out while
nobody is under Maybe. The Maybe button replies "You're signed up as a Maybe and on the
waitlist. You can move up if a seat opens." and the event page shows "You said Maybe ·
on the waitlist". On the Discord post, held rows are listed under **⏳ Awaiting roster**
and **🚫 Outside skill range**.

### Read model

`roster_view(event, staff=...)` (`rosters/read_model.py`) returns each roster's capacity,
special seats, open seats, main list and fill list, plus the event's awaiting-sort and
out-of-range lists. Anyone who can see the event reads it at
`GET /api/events/<id>/rosters/`; the response schemas (`RosterView`, `RosterListView`,
`RosterEntry`, `RosterSeatView`) live in `rosters/schemas.py` and are generated into
`frontend/app/components/events/rosters.generated.ts` (`just py::gen-event-rosters`).

- **Fill is line order** for every viewer: fill tier, then `line_seq`, then signup id. This
  is the order of `line_rank`, `waitlist_position` and the Discord post. It is not the
  engine's promotion order: with the conduct gate's `back_of_line` on, the member promoted
  next can sit below `#1`. Promotion order stays private because it would reveal a
  conduct deferral.
- **Held-seat details are staff-only.** For everyone else `held_for_note` and
  `held_for_discord_id` are blank; the held seat itself is still listed.
- **Entries** carry only fields the public signup payload already has: signup and user ids,
  status, commitment, the placement fields, `line_seq`, `signed_up_at`, `placed_at` and the
  seat kind. No username, MMR or Discord id.
- **Priority seats** carry `role_id`, `role_name` and `role_color` (the Discord role's
  name and colour, empty and `0` when the guild cannot be read; a failed guild read is
  remembered for 60 seconds).

`ready_check_population(event, scope)` is the members in the check's scope, never those
out of range.

## Roster board

The event page's **Roster** tab renders the read model as a board
(`frontend/app/components/events/rosters/RosterBoard.tsx`). It replaces the old Signups
and Waitlist tabs; `/events/<id>/signups` and `/events/<id>/waitlist` redirect to
`/events/<id>/roster`. Each roster is one row of tracks:

```text
┌ Sign Ups  5/10 · 2 open  [Hold seat] ┐ ┌ Waitlist  3 ────────────────┐ ┌ Priority ─────┐
│ 1 of 4 filled                        │ │ Tier 0                      │ │ @Veterans     │
│ [Captain  alice        ] [Release]   │ │ #1 bob      Maybe  [Place]  │ │ carol  [Rel.] │
│ [Captain  Open         ] [Grant]     │ │ #2 dave            [Place]  │ │ [Open] [Grant]│
│ Held                                 │ │ Tier 1                      │ └───────────────┘
│ [Held for Returning coach] [Grant][x]│ │ #3 erin            [Place]  │
│ frank Approved  3,200        [⋮]     │ └─────────────────────────────┘
└──────────────────────────────────────┘
┌ Awaiting roster ─────────────────────┐ ┌ Outside skill range ────────┐
└──────────────────────────────────────┘ └─────────────────────────────┘
```

| Track | What it lists |
|---|---|
| **Sign Ups** (Main) | The roster's staff seat tiles and held seats, then everyone holding a general seat. The count is seated / capacity and open seats. |
| **Waitlist** | The roster's fill list in line order, grouped by fill tier when there is more than one tier. `#n` is the place in that roster's line across tiers. |
| **Priority** | Priority seat groups with their Discord role name and colour, when the roster has any. A right rail at wide widths, a row above the tracks otherwise. |
| **Awaiting roster** / **Outside skill range** | Event-level holding panels, hidden when empty. |

The wording is the member wording above: **Sign Up**, **Maybe** and **Waitlist**. The
board shows the server's order and never re-sorts: it is line order, not promotion order.
A Maybe kept separate (`maybe_placement=separate`) is listed under the **Maybe** tab, which
shows only under `separate`; the Removed tab keeps a plain list.

Every row and every seat tile has one fixed height. Rows show the avatar, name, status
badges and the signed-up and placed times on one line; rank and MMR, conduct, RSVP
restriction, Friend ID and held-reason badges show when the track is wide enough and
otherwise move into the row's tooltip. Staff get **Sort** / **Place** on held and
waitlisted rows plus a row menu with every signup action (approve, confirm, waitlist,
restore, void withdrawal, transfer, Friend ID, remove); the history button stays inline.
A held seat's note is clamped to one line with the full text in its tooltip.

## Staff seats

Reserved, captain and held seats are filled only by staff, never by the engine. Every
special seat counts against its roster's capacity whether it is filled or not, so granting
one never displaces a seated member. The services are in `backend/events/rosters/seats.py`
and run under the event lock.

Special seats are optional. An event has captain or reserved seats only when its roster
template lists them in `special_seats`; the default roster and a template without
`special_seats` have none, and those events place members exactly as before. Events whose
captains are chosen at roll call leave captain seats out of the template.

A Maybe RSVP can be granted only a seat with `maybe_allowed`.

| Operation | What happens |
|---|---|
| Grant | The member moves into the seat from wherever they are: the fill list, a general seat, another roster, awaiting sort or out of range. A member who was not seated becomes approved (staff placement, like Approve). A general seat they leave is refilled from the line; a special seat they leave stays empty. |
| Release, back in line (`to=fill`) | The seat empties. The member goes on the seat roster's fill list at their gate distance, keeping their sign-up time, and the roster refills by its promotion rule, so they take a general seat if one is open and the line reaches them. |
| Release, remove (`to=none`) | The seat empties and the member is withdrawn by staff (restorable like any staff removal). |
| Hold | Adds a `held` seat for someone who has not signed up yet, with a staff note and an optional Discord id. Refused when the roster has no open general seat. When the person signs up they are placed like anyone else; staff grant them the held seat. |
| Cancel hold | Deletes an empty held seat and refills the general seat it kept. |

Grant and release need a reason under every staff reason policy. They are recorded in the
signup ledger as `seat_granted` and `seat_released` (placement actions) with the seat id,
kind and roster key. Hold and cancel are logged (`seat_held`, `seat_hold_cancelled`).

- A member who leaves a special seat any other way (withdrawal, rejection, demotion, a switch
  to Maybe, a ready-check drop) empties it: the next refill clears the link
  (`seat_vacated`). A restored member comes back to a general seat, not the special one.
- Maybe RSVPs cannot be granted a seat yet. A place in a staff-granted seat cannot be
  transferred or swapped (`special_seat`).
- Template seats change only as described under [Event rosters](#event-rosters); held seats
  are never touched by a template edit.

Who a seat is held for is staff data. The event payload blanks `held_for_note`,
`held_for_discord_id` and `granted_by`; staff read them from `GET /api/events/<id>/rosters/`,
whose rosters carry `seats` (reserved, captain, priority) and `held`. Main-list entries carry
`seat_kind`.

The Discord signup post marks a seat occupant in Signed Up (`alice · Captain`) and lists
empty seats in their own fields, "Open staff seats" and "Held seats", with the roster name
when the event has more than one. The note and Discord id are never shown. An event without
special seats posts exactly as before.

On the web, staff manage seats from the [roster board](#roster-board): each seat is a tile
with Grant, Release and Cancel hold, and each roster's Sign Ups track has **Hold seat**.
Occupants carry a `RosterSeatChip` on their row.

## API

- Staff seats (event staff only, 403 otherwise; refusals are 400 `{"error": ...}`):
    - `POST /api/events/<id>/rosters/<key>/seats/` `{note, discord_id?}` holds a seat (201).
    - `POST /api/events/roster-seats/<seat_id>/grant/` `{signup_id, reason}`.
    - `POST /api/events/roster-seats/<seat_id>/release/` `{reason, to: "fill" | "none"}`.
    - `DELETE /api/events/roster-seats/<seat_id>/` cancels an empty hold (204).

    Grant and release return `{seat, signup}`.
- Event detail (`GET /api/events/<id>/`) and the internal task endpoint return the template,
  the four settings and a read-only `rosters` list (`EventRosterOut`, seats included). The
  event list does not.
- Series and org-default endpoints read and write the template and settings.
- Signup payloads carry the placement fields read-only.
- `GET /api/events/<id>/rosters/` returns the [read model](#read-model) to anyone who can see
  the event; held-seat notes and Discord ids are filled in for event staff only.

## Test data

The last populate step, "Event Rosters", backfills rosters and placements for every
populated event, so the test database looks like a migrated one.
