# Rosters

An event can seat members on several independent rosters, each with its own capacity,
skill gates and special seats. This page describes the data model. The placement engine
that seats members on rosters comes later (#520); until then signups are seated exactly as
before, by `max_players` and the waiting list.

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

The same mixin adds four settings that later issues act on. They are stored and copied
through series like every other event setting, and have no effect yet.

| Setting | Values (default first) | Used by |
|---|---|---|
| `maybe_placement` | `separate`, `fill_list` | Maybe RSVPs on the fill list (#521) |
| `multi_roster_fit` | `awaiting_sort`, `first_roster` | placement engine (#520) |
| `pre_cull_promotion` | `line_order`, `main_tier0_only` | placement engine (#520) |
| `allow_single_game_signups` | `false`, `true` | single-game signups |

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

!!! warning "Not authoritative yet"
    Nothing writes placement after the migration until the placement engine lands (#520).
    Signups made or changed in between keep `placement=none` or a stale value, so read
    `status` for seating. The engine re-runs the same mapping
    (`events.rosters.backfill.backfill_event_rosters`) before it takes over.

## API

- Event detail (`GET /api/events/<id>/`) and the internal task endpoint return the template,
  the four settings and a read-only `rosters` list (`EventRosterOut`, seats included). The
  event list does not.
- Series and org-default endpoints read and write the template and settings.
- Signup payloads carry the placement fields read-only.

## Test data

The last populate step, "Event Rosters", backfills rosters and placements for every
populated event, so the test database looks like a migrated one.
