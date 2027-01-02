# API Endpoints

All API endpoints are prefixed with `/api/`.

## Authentication

Authentication is handled via Discord OAuth through django-social-auth.

### Test Endpoints

For E2E testing, the following endpoints are available:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/tests/login-user/` | POST | Login as regular user |
| `/api/tests/login-staff/` | POST | Login as staff user |
| `/api/tests/login-admin/` | POST | Login as admin user |
| `/api/tests/login-as/` | POST | Login as any user by PK |
| `/api/tests/tournament-by-key/{key}/` | GET | Get tournament by test config key |

!!! warning "Test Only"
    These endpoints are only available in test/development environments.

#### Login As User

```bash
POST /api/tests/login-as/
Content-Type: application/json

{"user_pk": 123}
```

Returns user details and sets session cookies.

## Users

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/users/` | Public roster, open to anyone: a plain list of `pk`, `username`, `nickname`, `discordNickname`, `avatar`, `avatarUrl`, `discordId`, `steam_account_id`, `positions` |
| GET | `/api/users/maintainers/` | Site maintainers shown on the About page, same public fields as the roster |
| GET | `/api/users/{id}/` | Get a user: full profile for the user themselves and site staff, public fields (same as the roster) for everyone else |
| PUT | `/api/users/{id}/` | Update user |
| GET | `/api/current_user` | Signed-in user's profile and role IDs |
| GET, POST | `/api/users/{id}/steam-verification/` | Read or set Friend ID verification (see below) |
| GET | `/api/users/search/` | Search users by name or Steam ID (see below) |
| POST | `/api/avatars/refresh/` | Queue a refresh of every user's Discord avatar, at most once an hour. Site staff only; daily Celery beat jobs keep avatars fresh |

The roster leaves out privilege, account, role and verification fields. Read those for the
signed-in user from `/api/current_user`. `GET /api/users/{id}/` returns them only to that user
and to site staff; other viewers, signed in or not, get the public fields. `PATCH`/`PUT` still
return the full profile to any allowed editor, including org staff (#1335).

### Current User

For a signed-in user, `/api/current_user` returns the user's profile plus the role ID lists
the frontend gates on: `admin_organization_ids`, `staff_organization_ids`,
`admin_league_ids` and `staff_league_ids` (see [Roles](../dev/auth/roles.md)), and:

| Field | Type | Description |
|-------|------|-------------|
| `member_organization_ids` | int[] | Sorted, deduplicated union of the organizations the user is a member of (`OrgUser`), admins or staffs, and the organizations of leagues the user admins or staffs. The `/tournaments` page uses it to fill the "Your organizations" tier |
| `steam_account_not_found` | bool | Steam reported the user's Friend ID as not found and staff have not verified it. Drives the Friend ID banner |

### User search

`GET /api/users/search/?q=<term>` finds users by username, site nickname, Discord
username or global name, and a numeric `q` also by Steam ID. `q` needs at least 2
characters (400 otherwise). Returns at most 20 `TournamentUserSerializer` rows. Requires
a signed-in user.

| Params | Who | Returns |
|--------|-----|---------|
| `q` | Any signed-in user | Matching site users |
| `q`, `org_id`, optional `league_id` | Org staff (403 otherwise) | Also matches the org's server nicknames, ranks its members first, and adds `guildNickname`, `membership` (`league`, `org`, `other_org` or null) and `membership_label` |
| `q`, `org_id`, `scope=org_members` | Anyone who may view the org's member list: org staff, staff of its leagues, and its members while the list isn't private (403 otherwise, including an unknown org) | Only that org's members, matched on the same names plus its server nicknames, ordered by username, with the plain fields and no membership annotations |

`scope=org_members` without `org_id`, or any other `scope`, is a 400. The spot transfer
dialog uses the member scope for a member giving their own place (see
[Spot transfer](../features/events.md#spot-transfer)).

### Steam Friend ID verification

`/api/users/{id}/steam-verification/` reads and sets whether staff have verified a user's
Steam Friend ID. See [Steam Friend ID verification](../features/steam-friend-id.md) for
who may verify and what to check first. Requires a signed-in user.

**GET** returns 200 when the viewer is site staff, or event staff of an event the user
signed up to themselves; otherwise 403.

```json
{
  "steam_account_id": 123456789,
  "steam_account_verified": false,
  "steam_account_verified_at": null,
  "steam_account_verified_org_name": null,
  "steam_account_exists_checked": true,
  "steam_profile_url": "https://steamcommunity.com/profiles/76561198083722517",
  "dotabuff_url": "https://www.dotabuff.com/players/123456789",
  "can_verify": true
}
```

The two URLs are `null` when the user has no Friend ID. `can_verify` is always `false` on
the viewer's own row.

**POST** sets or clears verification. The body must carry the Friend ID the client
displayed:

```json
{"verified": true, "steam_account_id": 123456789}
```

| Status | Body | When |
|--------|------|------|
| 200 | Same as GET | Applied. Verifying an already verified ID keeps the original date and org |
| 400 | `{"error": "...", "detail": [...]}` | Invalid body (unknown keys, missing fields, `steam_account_id` < 1) |
| 400 | `{"error": "User has no Friend ID", "code": "no_steam_account_id"}` | The user has no Friend ID |
| 403 | DRF default | The caller may not verify this user, including any caller acting on themselves |
| 404 | DRF default | Unknown user |
| 409 | `{"error": "The Friend ID changed since you loaded it", "code": "id_changed", "steam_account_id": 987654321}` | The stored ID differs from `steam_account_id` in the body |

The Zod binding is generated from `backend/user/steam_verification/schemas.py` with
`just py::gen-steam-verification` (CI runs it with `--check`).

## Tournaments

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/tournaments/` | Paginated tournaments with nested teams, games and drafts (see [Full tournament lists](#full-tournament-lists)) |
| POST | `/api/tournaments/` | Create tournament |
| GET | `/api/tournaments/{id}/` | Get tournament |
| GET | `/api/tournaments/{id}/viewer/` | What the requesting user may do: `{"can_edit_tournament": bool}`. Uncached, unlike the detail payload |
| PUT | `/api/tournaments/{id}/` | Update tournament |
| DELETE | `/api/tournaments/{id}/` | Delete tournament |
| GET | `/api/tournaments-list/` | Lightweight tournament list (the `/tournaments` page) |
| GET | `/api/tournaments-basic/` | Paginated tournaments with teams (see [Full tournament lists](#full-tournament-lists)) |
| POST | `/api/tournaments/{id}/members/` | Add one player (`user_id` or a Discord member) |
| DELETE | `/api/tournaments/{id}/members/{user_id}/` | Remove one player and leave the rest. `404` `not_a_member` if they aren't in the tournament. Use this rather than a `PATCH` of the whole `user_ids` list, which drops players other admins added meanwhile |

### Full tournament lists

`GET /api/tournaments/` and `GET /api/tournaments-basic/` are public and always paginated,
newest `date_played` first, then by `pk` descending, so pages never overlap. For the
`/tournaments` page use `/api/tournaments-list/`, whose rows carry no nested teams or users.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `page` | int | 1 | Page number. A value that is not a positive integer, or a page past the end, returns `404` `{"detail": "Invalid page."}` |
| `page_size` | int | 24 | Results per page, capped at 100. An invalid value falls back to 24 |
| `organization` | int | | `/api/tournaments/` only: filter by the league's organization ID. A non-integer returns 400 |
| `league` | int | | `/api/tournaments/` only: filter by league ID. A non-integer returns 400 |

The response is DRF's page-number envelope. Before this change both endpoints returned a bare
array of every tournament; callers that need all rows follow `next` until it is `null`.

```json
{
  "count": 57,
  "next": "https://.../api/tournaments/?page=2",
  "previous": null,
  "results": [{"pk": 900, "name": "Weekly Cup", "teams": [], "games": []}]
}
```

The cache key holds only the parameters above, so other query parameters share one entry;
`next` and `previous` are built from each request's own URL.

### Tournament List

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/tournaments-list/` | Tournament rows without nested teams or users | No |

**Query Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `organization` | int | | Filter by the league's organization ID. Cannot be combined with `organizations` (400) |
| `organizations` | string | | `mine`, or comma-separated organization IDs (at most 100, each a positive integer, otherwise 400). Matches tournaments of any of them; an empty value matches none. `mine` expands to the requesting user's `member_organization_ids` (none when anonymous) and has no cap |
| `open_signups` | `1` or `0` | `0` | `1` adds tournaments whose source event currently takes user signups (see below) to the organization filter, or returns only those without one. Any other value returns 400 |
| `league` | int | | Filter by league ID |
| `bucket` | string | | `upcoming` or `archived` (see below). Any other value returns 400 |
| `search` | string | | Trimmed. Ignored under 2 characters, cut to 64. Case-insensitive match on tournament, organization or league name |
| `page` | int | | Page number, at least 1. Turns on pagination. Requires `bucket`, otherwise 400. For `archived`, use `page=1` for the first page and follow `next` |
| `cursor` | string | | Opaque archived position, taken from a previous page's `next`. Turns on pagination. Requires `bucket=archived` and no `page`; a malformed value returns 400 |
| `page_size` | int | 24 | Results per page, at most 100. Only applies with `page` or `cursor` |

**Buckets:**

- **`upcoming`**: state `future` or `in_progress` and `date_played` on or after the start
  of the current UTC day minus 2 days. Ordered `in_progress` first, then today and later,
  then the recent past, each by `date_played` ascending.
- **`archived`**: everything not upcoming, newest `date_played` first.
- No `bucket`: every tournament, newest `date_played` first.

**Open signups:** a tournament's signups are open when one of its source events
(`Event.tournament`) is in state `signups_open` with `allow_user_signups` on. That is
the self-serve admission rule in `events/signups/admission.py`, the same one the signup
endpoint, `process_rsvp`, `create_tentative_signup` and a member's own
`signups/<id>/reinstate/` apply; `signups_open_at` and
`signup_deadline_hours` do not change it. With `allow_user_signups` off, members get a
400 ("Self sign-ups are disabled for this event; ask an organizer to add you.") while
staff can still add or reinstate them through `admin-signup` and `reinstate`. The `/tournaments` page's
"My organizations" view sends `organizations=mine&open_signups=1` on Upcoming and only
`organizations=mine` on Archived. The cache key holds the expanded organization IDs, so
users with the same memberships share an entry and nothing is cached per user.

`league`, `bucket` and `search` narrow whatever the organization filters select.

**Response:**

Without `page` or `cursor`, a bare array (unchanged). With either, the paged envelope:

```json
{
  "count": 30,
  "next": "https://.../api/tournaments-list/?bucket=archived&page_size=24&cursor=MjAyNi0xMS0x...",
  "previous": null,
  "results": [
    {
      "pk": 900,
      "name": "Weekly Cup",
      "date_played": "2026-11-14T18:00:00Z",
      "timezone": "America/New_York",
      "tournament_type": "double_elimination",
      "state": "future",
      "league": {
        "pk": 1,
        "name": "Spring League",
        "organization_name": "DTX Gaming",
        "organization_id": 1,
        "organization_logo": "https://..."
      },
      "user_count": 40,
      "signups_open": false
    }
  ]
}
```

**Archived pages use a keyset cursor.** `next` on an `archived` page drops `page` and
carries `cursor`, which encodes the last row's `(date_played, pk)`. The next page holds the
rows strictly after it in `date_played` descending, `pk` descending order, so a tournament
that enters or leaves the archive between requests cannot shift later rows: none is skipped
or repeated. Archived pages are forward-only, so `previous` is always `null`; `count` is the
current archive size. Clients should read `cursor` out of `next` rather than build it. A
legacy `page=N` request past the first still returns that offset page, but its `next` is a
cursor. `upcoming` keeps page numbers.

`league` is `null` for a tournament without a league; `organization_id`,
`organization_name` and `organization_logo` are `null` when the league has no organization
(or, for the logo, when the organization has none). `signups_open` tells whether the
tournament's signups are open as defined above.

!!! note
    Search results are not cached. Other results are cached for 10 minutes, keyed by every
    parameter including `cursor` and `page_size`, and invalidated
    when any Tournament, League, Organization or Event changes, so an event state or
    `allow_user_signups` change shows up in `signups_open` and `open_signups=1` results on the next request.

## Teams

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/teams/` | List teams (site staff only) |
| POST | `/api/teams/` | Create team (tournament staff; site staff for a team with no tournament) |
| GET | `/api/teams/{id}/` | Get team |
| PATCH / PUT | `/api/teams/{id}/` | Update team (tournament staff) |
| DELETE | `/api/teams/{id}/` | Delete team (tournament staff) |
| POST / GET | `/api/teams/{id}/<action>/` | [Team management](#team-management) (tournament staff) |

### Updating a team

- A captain or deputy who is not a member, or a deputy who is also the captain, is
  refused with 400.
- New members are added before old ones are removed, so replacing the whole roster in
  one request keeps the team.
- Emptying `member_ids` on a team that bracket games or hero drafts use is refused with
  400:

    ```json
    {"member_ids": ["This team is used by bracket games or hero drafts; remove it from those first."]}
    ```

- Emptying `member_ids` on a team nothing uses deletes the team, and the response is
  `204 No Content` with an empty body instead of the team.
- A change of `captain_id` moves every draft round of the old captain in that tournament
  (picked and unpicked) to the new captain, resets the team's draft presence, and
  refreshes a live team draft or hero draft. The `player_picked` events keep the
  original picker. Setting the captain to `null` moves no rounds, and neither does a
  change where the old or new captain also captains another team in the tournament.
- Every update that changes the name, captain, deputy or roster writes one `legacy_patch`
  row to the team audit log (`TeamLog`), with the roster before and after and the fields
  that changed. Moving the team to another tournament also writes one, with
  `tournament_id` in `fields_changed` and `before_tournament_id` in the details. The
  row's name and tournament columns hold the values after the update. Updates to only
  `draft_order`, `current_points` or `placement` write no row. Every row sends
  `team_roster_changed`, renames included.
- Setting `placement` from a number to `null` reopens the team, and is refused with
  `409` while one of its members or stand-ins is also on another team in the tournament
  that has no placement. Nothing is saved and no audit row is written. See
  [Placement and roster conflicts](#placement-and-roster-conflicts).

### Deleting a team

`DELETE /api/teams/{id}/` (tournament staff) refuses a team that bracket games, hero
drafts, bracket slots, lobbies or tournament results still use, instead of deleting
those rows with it:

```json
{
  "code": "team_in_use",
  "detail": "Radiant Five is still used by 2 games and cannot be deleted.",
  "usage": [
    {
      "model": "tournament.Game",
      "label": "game",
      "label_plural": "games",
      "count": 2,
      "teams": [{"pk": 41, "name": "Radiant Five"}]
    }
  ]
}
```

The status is `409`. `usage` has one entry per kind of record, and `count` is an
integer. A team nothing uses is deleted (`204`), and the deletion writes a
`team_deleted` row to the team audit log with the roster before it.

`GET /api/teams/{id}/usage/` (tournament staff) answers what a DELETE would refuse on,
without deleting or logging anything:

```json
{"in_use": true, "detail": "Radiant Five is still used by 2 games and cannot be deleted.", "usage": [...]}
```

`detail` and `usage` match the `409` body; a team nothing uses gets
`{"in_use": false, "detail": null, "usage": []}`. Regenerating a tournament's teams
checks every team this way first and deletes nothing if any is in use.

### Team management

Staff endpoints for changing one team. Each takes a `reason`, writes one row to the
team audit log (`TeamLog`, `via: "web"`) and sends `team_roster_changed`. Only
tournament staff can use them: site staff, the league's admins and staff, and the
organization's owner, admins and staff. A team without a tournament can't be managed.

| Method | Endpoint | Body |
|--------|----------|------|
| POST | `/api/teams/{id}/set-captain/` | `{user_id, reason, acknowledged_codes?}` |
| POST | `/api/teams/{id}/set-deputy/` | `{user_id, reason, acknowledged_codes?}`; `user_id` is an int or `null` (`null` clears the deputy) |
| POST | `/api/teams/{id}/dropout/` | `{user_id, reason, acknowledged_codes?}` |
| POST | `/api/teams/{id}/restore/` | `{user_id, reason, acknowledged_codes?}` |
| POST | `/api/teams/{id}/standins/` | `{user_id, reason, acknowledged_codes?}` |
| POST | `/api/teams/{id}/standins/remove/` | `{user_id, reason, acknowledged_codes?}` |
| POST | `/api/teams/{id}/sub-in/` | `{standin_id, replacing_id?, reason, acknowledged_codes?}`; `replacing_id` is an int or `null` |
| POST | `/api/teams/{id}/replace-captain/` | `{user_id, mark_outgoing_dropout?, reason, acknowledged_codes?}`; `mark_outgoing_dropout` defaults to `true` |
| POST | `/api/teams/{id}/rename/` | `{name, reason, acknowledged_codes?}` |
| GET | `/api/teams/{id}/history/?page=&page_size=` | none |
| GET | `/api/teams/{id}/usage/` | none |

`reason` is trimmed and at most 500 characters. `acknowledged_codes` is the
[staff override](../development/staff-overrides.md) field; every action accepts it, but
only `standins/` and `replace-captain/` can return a `409`. `standins/` checks the team's
stand-in limit and the event's eligibility rules; `replace-captain/` checks only the
eligibility rules, and only for a new captain who is not already a member, stand-in or
dropout of the team.

| Outcome | Status | Body |
|---------|--------|------|
| Success | 200 | The refreshed team (see the fields below) with `can_manage_team: true` |
| Not logged in | 401 | `{detail}`, with a `WWW-Authenticate` header |
| Logged in but not tournament staff, or the team has no tournament | 403 | `{"code": "not_permitted", "detail": ...}` |
| Team not found | 404 | `{detail}` |
| Invalid field, unknown user, or a missing `reason` with no `acknowledged_codes` | 400 | Field errors, e.g. `{"reason": ["This field is required."]}` |
| Missing `reason` on an override retry (`acknowledged_codes` not empty) | 400 | `{"code": "override_reason_required", ...}` |

A missing `reason` therefore has two shapes. The field error is for a first attempt;
`override_reason_required` is for a retry that echoes `acknowledged_codes`, which the
override dialog (`useOverrideRetry`) shows on its reason field. Clients that send
`acknowledged_codes` must handle both.
| Refused by the team service | 400 | `{code, detail}`, e.g. `{"code": "not_member", "detail": "..."}` |
| Override needed | 409 | The staff override body |

Refusal codes include `already_captain`, `captain_not_member` (`set-captain/` with a
user who is neither a member nor a stand-in), `already_deputy`, `no_deputy`,
`deputy_is_captain`, `deputy_not_member`, `deputy_is_standin`, `not_member`,
`not_dropout`, `not_standin`, `already_on_team`, `on_other_team`,
`replacing_not_member`, `last_member` (a dropout can't empty the team),
`leadership_invariant`, `name_blank`, `name_too_long` and `name_unchanged`.
`captain_not_member`, `deputy_not_member` and `deputy_is_captain` are the same code
strings that `leadership_problems` uses (below).

`on_other_team` counts only the tournament's live teams (no `placement`). A player on a
team that already has a placement is free for every action on another team, and the
placed team's rows are left as they are, so the player is listed on both. The detail
names the live team and ends with `If that team is out of the tournament, set its
placement first.`

#### Replace captain

`POST /api/teams/{id}/replace-captain/` makes `user_id` captain in one audited step
(`replace_captain` in the audit log). The user can be a member, stand-in or dropout of
this team, or any other tournament or organization user who is not on another live team.

1. The user becomes a member: they leave the stand-ins and dropouts, and join the
   tournament's players if they weren't one.
2. If the user was the deputy, the deputy is cleared.
3. The user becomes captain. Draft rounds and live drafts follow, as for `set-captain/`.
4. With `mark_outgoing_dropout` (the default), the old captain moves from members to
   `left_members`. No automatic succession runs. With `false` they stay a member.

It refuses with `already_captain` when the user already captains the team, and with
`on_other_team` when the user is on another live team. Picking the current captain when
they are not a member adds them back as a member instead. The audit row's `details` add `replacing_user_id`,
`new_captain_source` (`member`, `standin`, `dropout` or `outside`) and `outgoing`
(`dropped`, `kept`, `not_member` or `none`).

A successful action can also change rows outside the team: a subbed-in stand-in or a new
captain joins the tournament's players, and a captain change moves draft rounds and
resets hero draft readiness. Refetch the tournament after a success; the returned team is
for the management dialog.

#### Stand-in override

Adding a stand-in over the team's limit first answers `409`:

```json
{
  "code": "override_required",
  "blocked": false,
  "violations": [
    {
      "code": "team_standin_cap",
      "rule": "override-warning",
      "category": "team",
      "message": "The team already has 2 stand-ins (limit 2).",
      "blocking": false,
      "params": {}
    }
  ]
}
```

Retry with the code acknowledged and a reason:

```json
{"user_id": 57, "reason": "Two players stuck in traffic", "acknowledged_codes": ["team_standin_cap"]}
```

The audit row records the code in `override_rules`, and the violation in
`details.violations`.

#### History

`GET /api/teams/{id}/history/` returns the team's audit rows, newest first, 25 per page
(`page_size` up to 100). It still works after the team is deleted. Rows belong to the
tournament and organization the team had when they were written; staff see the rows for
the tournaments they can edit. Once the tournament is gone, the organization's staff
can read them, and site staff can read rows with no organization. A viewer who can read
none of the rows gets `403`. An unknown team with no rows gets `404` for site staff and
`403` for everyone else, so the status does not reveal which team ids exist.

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": 310,
      "action": "set_captain",
      "via": "web",
      "actor": {"pk": 3, "username": "organizer", "nickname": null, "avatarUrl": null},
      "target": {"pk": 57, "username": "newcaptain", "nickname": "Captain", "avatarUrl": null},
      "reason": "Old captain stepped down",
      "override_rules": [],
      "details": {
        "before": {"name": "Radiant Five", "captain_id": 12, "deputy_captain_id": null,
                   "member_ids": [12, 57], "dropin_ids": [], "left_ids": []},
        "after": {"name": "Radiant Five", "captain_id": 57, "deputy_captain_id": null,
                  "member_ids": [12, 57], "dropin_ids": [], "left_ids": []}
      },
      "team_name": "Radiant Five",
      "team_id": 41,
      "created_at": "2026-11-19T18:02:11.512Z"
    }
  ]
}
```

`actor` and `target` use the tournament user shape (abridged above) and are `null` for
system rows or deleted users.

Each row also has `before_state_id` and `after_state_id` (UUIDs of
[recorded states](#recorded-team-states), or `null`) and `state_availability`:
`recorded`, or `unavailable_pre_capture` for rows written before states were recorded. A
deletion row has a `before_state_id` and a `null` `after_state_id`.

#### Recorded team states

`GET /api/team-states/{state_id}/` returns one immutable team state. Anyone may call it,
but the state must be readable from the scope it was **recorded** in: anyone can read
it while its tournament still exists and still has the same league and owning
organization; site staff, staff of the recorded organization, and staff of the recorded
league while that league still belongs to that organization can read it after a move or
deletion. Anything else, including an unknown id, is `404`. A state of a team with no
tournament is site-staff only. Responses are never cached.

```json
{
  "id": "6f1c2a8e-5b7d-4c1e-9f0a-2d3b4c5e6f70",
  "team_identity_id": 42,
  "revision": 7,
  "schema_version": 1,
  "recorded_at": "2026-11-27T18:00:00Z",
  "origin": "mutation",
  "view_mode": "pinned",
  "payload": {
    "name": "Team North", "captain_id": 10, "deputy_captain_id": 11,
    "member_ids": [10, 11, 12], "dropin_ids": [], "left_ids": [],
    "league_user_ids": [], "draft_order": 1, "points": 0, "placement": null,
    "rating_context": {"organization_id": 2, "game_type": "dota2", "league_id": 3},
    "draft_mmr_by_user_id": {"10": 4000, "11": 3500, "12": 3000},
    "total_draft_mmr": 10500
  },
  "people": {
    "10": {"pk": 10, "available": true, "username": "north10", "nickname": null,
           "avatar": "hash", "discordId": "123", "discordNickname": null,
           "avatarUrl": "https://cdn.example/avatar.png"},
    "12": {"pk": 12, "available": false}
  }
}
```

- `origin` is `creation`, `rollout_baseline`, `mutation` or `capture_refresh`.
- `payload` is frozen. `people` is read when the request is made, so names and avatars
  are current; a deleted account is `{"pk": N, "available": false}`.
- `league_user_ids` are LeagueUser ids and are not in `people`.
- `rating_context.organization_id` is the organization whose MMR was recorded: the
  league's organization, else the organization of the event that created the tournament.
  It is `null` when there is neither, and in leagueless states recorded before event
  organizations were used.
- There is no endpoint that creates or changes a state.

#### Team fields

- `GET /api/teams/{id}/` and the action responses list `left_members` (dropouts) as user
  objects and add `leadership_problems`. Team detail is public, so anyone can read both;
  neither reveals anything new, since the bracket payload already lists dropouts and
  `leadership_problems` follows from the public captain, deputy and member ids.
- `GET /api/teams/{id}/` adds `can_manage_team`: true when the viewer could use the
  management endpoints on this team. It is `false` for anonymous viewers and for a team
  without a tournament.
- When `can_manage_team` is true, `GET /api/teams/{id}/` and the action responses also
  carry `organization_pk` and `league_pk` (the tournament's, or `null`) and
  `other_team_user_pks` (members and stand-ins of the tournament's other live teams,
  those with no `placement`) and `other_teams`. The stand-in and captain pickers use
  them. They are computed per request, outside the team cache.
- `other_teams` lists every other team in the tournament, live and placed, live teams
  first, then by placement and name. Dropouts are left out:

    ```json
    [{"pk": 42, "name": "TM Delta", "placement": 4, "member_pks": [61, 62, 63], "dropin_pks": []}]
    ```

- Teams in the tournament payload (`GET /api/tournaments/{id}/`) also carry
  `leadership_problems`.
- `leadership_problems` lists a captain or deputy who is not a member, or a deputy who is
  also the captain, and is empty for a healthy team:

    ```json
    [{"field": "captain", "code": "captain_not_member", "message": "Captain must be a member of the team."}]
    ```

    `field` is `captain` or `deputy_captain`; `code` is `captain_not_member`,
    `deputy_not_member` or `deputy_is_captain`. Fix one with `set-captain/` or
    `set-deputy/`.

### Placement and roster conflicts

A team with a `placement` is out of the tournament, and its players are free to join
other teams. These requests can reopen a placed team by clearing its placement:

- `PATCH /api/bracket/tournaments/{tid}/teams/{id}/placement/` with
  `{"placement": null}` (tournament staff; a positive integer sets the placement);
- `POST /api/bracket/games/{id}/advance-winner/` with `{"winner": null}`, which clears
  the loser's placement, and on a grand final or a single-elimination final both
  finalists';
- `POST /api/bracket/games/{id}/advance-winner/` with the other team as `winner`, which
  reopens the team that lost before;
- `POST /api/bracket/tournaments/{tid}/save/` (the bracket toolbar's Save), when the saved
  bracket clears or removes a result;
- `DELETE /api/steam/games/{id}/unlink-match/` and
  `POST /api/steam/suggestions/{id}/confirm/`, when unlinking or confirming a Steam match
  changes or clears the game's winner;
- `PATCH /api/teams/{id}/` with `placement: null`.

Each refuses with `409` while a member or stand-in of a reopened team is also on another
team that would be live, and changes nothing:

```json
{
  "code": "roster_conflict",
  "error": "delta_1 also play for TM Bravo. Resolve that before reopening this team.",
  "details": {"team_id": 42, "user_ids": [61]}
}
```

Move the player off the live team first, then clear the placement.

Automatic Steam linking never reopens such a team. `POST /api/steam/auto-assign/` skips
the game and lists it in `skipped_roster_conflicts` (`game_id`, `match_id`, `team_id`,
`user_ids`); `POST /api/steam/auto-link/` skips it and counts it in
`skipped_roster_conflict_count`. Both leave the game unchanged and log
`game_link_skipped_roster_conflict`.

### Saving a bracket

`POST /api/bracket/tournaments/{tid}/save/` refuses with `400` and changes nothing when a
match's `radiantTeam` or `direTeam` is not a team of that tournament:

```json
{
  "code": "team_not_in_tournament",
  "error": "Bracket references teams that are not in this tournament",
  "team_ids": [87]
}
```

### Stale bracket saves

`GET /api/bracket/tournaments/{tid}/` returns a `version` alongside `matches`. It covers
the fields Save writes (teams, results, status, links, Swiss records), not lobby or
draft state. Send it back as `version` with `POST /api/bracket/tournaments/{tid}/save/`.
If any of those fields changed since, for example another admin set a result, Save
changes nothing and returns `409`:

```json
{
  "code": "bracket_stale",
  "error": "The bracket changed since you loaded it. Reload to see the latest results.",
  "details": {"current_version": "…"}
}
```

A successful Save returns the new `version`. A Save without `version` is not checked.

## Games

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/games/` | List games (site staff only) |
| POST | `/api/games/` | Create game |
| GET | `/api/games/{id}/` | Get game |

Game, tournament and bracket responses include a `lineup` block next to the live
`radiant_team`/`dire_team` ids, which stay live for editing and bracket progression:

```json
{
  "status": "locked",
  "version": 2,
  "active_revision_id": "0d2e...",
  "kind": "correction",
  "recorded_at": "2026-11-27T19:00:00Z",
  "available": true,
  "radiant": {"state_id": "6f1c...", "team_identity_id": 42, "name": "Team North", "captain_id": 10},
  "dire": {"state_id": "9a8b...", "team_identity_id": 43, "name": "Team South", "captain_id": 20},
  "winner_side": "radiant"
}
```

`status` is `live_preview` (pending, not locked), `locked`, `unknown_pre_rollout` (live
or completed before lineup history existed) or `no_complete_lineup` (a bye or a game
with one team). `available` is `false`, with null sides, when the caller may not read
the locked revision. A side the caller may not read is `null`.

### Game lineups

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/game/{id}/lineup/lock/` | Lock the current pair of teams |
| POST | `/api/game/{id}/lineup/correct/` | Record a new lineup version |
| GET | `/api/game/{id}/lineup/history/` | Lineup versions, newest first |
| GET | `/api/game/{id}/lineup/revisions/{revision_id}/` | One lineup version |

**Lock** takes `{"expected_version": N}`, where `N` is the game's `lineup.version`.
**Correct** takes `{"expected_version": N, "reason": "...", "radiant_team_id": 1,
"dire_team_id": 2}`; the team ids are optional, and a side left out is recorded from the
team assigned now. The server picks the states; clients never post state ids. Both
need tournament staff (`403` otherwise) and return `{"lineup": <revision>, "game":
<bracket game>}`. Locking a game that already has a matching lock returns that lock.

| Status | `code` | When |
|--------|--------|------|
| 409 | `stale_lineup_version` | `expected_version` is not the current version; `details.current_version` has it |
| 400 | `lineup_requires_both_teams` | A side has no team, or both sides are the same team |
| 400 | `lineup_correction_required` | Lock on a game that started, is `unknown_pre_rollout`, or whose lock differs from its teams |
| 400 | `lineup_reason_required` | Missing reason, or longer than 500 characters |
| 400 | `lineup_result_must_be_unset` | A correction changes a team while the game has a result |
| 400 | `team_not_in_tournament` | A correction names a team from another tournament |
| 400 | `team_not_in_league` | On a game without a tournament, a team is not in a tournament of the game's league |
| 400 | `lineup_scope_required` | A correction changes a team on a game with no tournament or league |
| 400 | `lineup_active_lobby` | An open lobby past pregame uses the current lineup |
| 409 | `lineup_herodraft_in_progress` | The game's hero draft is under way |

Errors use `{"error": "...", "code": "...", "details": {...}}`.

**History** takes `limit` (1 to 100, default 25) and an opaque `cursor` from the
previous page's `next_cursor`. It returns `{game_id, revisions, states, people,
active_revision_id, active_version, next_cursor}`. **Revision detail** returns
`{game_id, revision, states, people, active_revision_id, active_version}`. A revision:

```json
{
  "id": "0d2e...", "game_id": 12, "version": 2, "kind": "correction",
  "recorded_at": "2026-11-27T19:00:00Z",
  "scope": {"organization_id": 2, "league_id": 3, "tournament_id": 7},
  "previous_revision_id": "51aa...", "previous_revision_unavailable": false,
  "radiant_team_identity_id": 42, "radiant_state_id": "6f1c...",
  "dire_team_identity_id": 43, "dire_state_id": "9a8b..."
}
```

`kind` is `explicit_lock`, `lobby_lock`, `automatic_start`, `unplayed_result`,
`correction` or `bracket_save`. `actor_id` and `reason` are added only for staff of the
recorded scope.
Each revision and each state is checked against the scope it was recorded in, as for
[recorded team states](#recorded-team-states): unreadable revisions are left out without
a count, an unreadable state id is `null`, and an unreadable previous revision sets
`previous_revision_unavailable`. A game with nothing readable, or an unknown revision,
is `404`. After a game is deleted, only staff of the recorded scope can still read its
lineup history.

## Steam / League Stats

Endpoints for Steam integration and league statistics.

### Leaderboard

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/steam/leaderboard/` | Paginated league leaderboard |

**Query Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `page` | int | 1 | Page number |
| `page_size` | int | 20 | Results per page |
| `sort_by` | string | `win_rate` | Sort field: `win_rate`, `games_played`, `avg_kda`; unknown values fall back to `win_rate` |
| `order` | string | `desc` | Sort order: `asc`, `desc` |

**Response:**

```json
{
  "count": 50,
  "next": "/api/steam/leaderboard/?page=2",
  "previous": null,
  "results": [
    {
      "user_id": 1,
      "username": "player1",
      "avatar": "https://...",
      "league_mmr": 3250,
      "mmr_adjustment": 150,
      "games_played": 25,
      "wins": 15,
      "losses": 10,
      "win_rate": 0.6,
      "avg_kda": 3.5,
      "avg_gpm": 450
    }
  ]
}
```

### League Stats

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/steam/league-stats/{user_id}/` | Get user's league stats | No |
| GET | `/api/steam/league-stats/me/` | Get current user's stats | Yes |

**Query Parameters (`{user_id}` only):**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `league` | int | | DraftForge league pk, mapped to its `steam_league_id`; takes precedence over `league_id`. 404 if the league does not exist or has no `steam_league_id` |
| `league_id` | int | `LEAGUE_ID` setting | Steam league id |

**Response:**

```json
{
  "user_id": 1,
  "username": "player1",
  "league_id": 1,
  "games_played": 25,
  "wins": 15,
  "losses": 10,
  "win_rate": 0.6,
  "avg_kills": 8.5,
  "avg_deaths": 4.2,
  "avg_assists": 12.3,
  "avg_kda": 3.5,
  "avg_gpm": 450,
  "avg_xpm": 520,
  "league_mmr": 3250
}
```


### League Player Summaries

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/steam/leagues/{league_pk}/player-summaries/` | Per-player ticket-match summaries and win-rate distribution for a DraftForge league | No |

Built from Steam league-ticket matches (`Match.league_id == League.steam_league_id`). A league
without a `steam_league_id` returns an empty summary; an unknown `league_pk` returns 404.

- **Rank** is by win rate among players with at least `min_games` (`LEAGUE_MMR_MIN_GAMES`)
  games; ties break on more games, then more wins. Players below the threshold get `rank`,
  `top_percent` and `bucket` as `null`.
- **`recent`** holds the last 10 results, oldest first. **`streak`** is the current run.
- **`distribution`** has 10 buckets of 10% win rate, counting ranked players only.

**Response:**

```json
{
  "league_pk": 20,
  "steam_league_id": 17938,
  "min_games": 5,
  "population": 84,
  "players": {
    "42": {
      "rank": 12,
      "top_percent": 15,
      "games": 20,
      "wins": 13,
      "losses": 7,
      "win_rate": 0.65,
      "bucket": 6,
      "recent": ["W", "L", "W", "W", "W"],
      "streak": { "result": "W", "count": 3 }
    }
  },
  "distribution": {
    "bucket_size": 10,
    "buckets": [{ "min": 0, "max": 10, "count": 1 }]
  }
}
```

!!! note
    Results are cached for 30 minutes and invalidated when the league's matches or any
    `PlayerMatchStats` row change.

## Organizations

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/organizations/` | List organizations | No |
| POST | `/api/organizations/` | Create organization | Admin |
| GET | `/api/organizations/{id}/` | Get organization details | No |
| PUT | `/api/organizations/{id}/` | Update organization | Org Admin |
| DELETE | `/api/organizations/{id}/` | Delete organization | Admin |

**Query Parameters (list):**

| Parameter | Type | Description |
|-----------|------|-------------|
| `user` | int | Filter by user membership (admin or staff) |

**Response (detail):**

```json
{
  "id": 1,
  "name": "DTX Gaming",
  "description": "Dota 2 gaming organization",
  "logo": "https://...",
  "admins": [{ "id": 1, "username": "admin" }],
  "staff": [{ "id": 2, "username": "staff" }],
  "leagues": [{ "id": 1, "name": "Spring League" }],
  "league_count": 2,
  "tournament_count": 5
}
```

The detail (and PATCH/PUT) response also carries per-viewer fields merged after the
cached block, so a lock or role change shows on the next request. None of them is
writable:

| Field | Meaning |
|-------|---------|
| `features` | Unlocked feature keys, e.g. `["contributions", "promotion", "conduct"]` |
| `can_use_promotion` | Promotion unlocked and the viewer is promoter, staff, admin, owner or site admin |
| `can_manage_promotion_templates` | Promotion unlocked and the viewer is org staff or above |
| `can_manage_promoters` | Promotion unlocked and the viewer is org admin or above |
| `can_view_contributions` | Contributions unlocked |
| `can_view_contributors` | Contributions unlocked and the viewer passes `can_view_org_members` |
| `can_manage_contributions` | Contributions unlocked and the viewer is org admin or above |
| `can_view_conduct` | Conduct unlocked and either the ranking is public or the viewer is org staff or above |
| `can_view_own_conduct` | Conduct unlocked and the viewer is a member of the org (has an `OrgUser`) |
| `can_view_conduct_details` | Conduct unlocked and the viewer is org staff or above |
| `can_manage_conduct` | Conduct unlocked and the viewer is org admin or above |
| `standing_tracks` | The viewer's unlocked standing tracks, the same list as [`standing/tracks/`](#organization-standing) |

The detail never includes feature notes, `enabled_by` or `enabled_at`. Reading the conduct
flags never creates the org's conduct settings row.

## Organization Members

Guides: [Org MMR per game](../features/org-mmr.md),
[MMR update requests](../features/mmr-update-requests.md).

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/organizations/{id}/users/` | Members as `OrgUserSerializer` rows with `game_mmrs` | `can_view_org_members` |
| PATCH | `/api/organizations/{id}/users/{org_user_id}/` | Edit a member's org MMR per game and base user fields (`nickname`, `steam_account_id`, `positions`) | Org staff |

**Member row** (the org users list and the PATCH response):

```json
{
  "pk": 12,
  "orgUserPk": 60,
  "mmr": 4200,
  "mmr_game_type": 1,
  "game_mmrs": {"1": 4200, "2": 2500},
  "league_mmr": null
}
```

- `mmr` is the org MMR for `mmr_game_type`. On these endpoints the game is Dota 2
  (`1`) unless the PATCH passes `?game_type=`.
- `game_mmrs` always lists every game; `0` means not set. Only these endpoints, claim
  requests (`target_game_mmrs`) and gated event signups (`org_user_game_mmrs`) carry
  the per-game set. Tournament, team and draft payloads carry `mmr` + `mmr_game_type`
  for their own game only.

**PATCH body:**

```json
{"game_mmrs": {"1": 4300, "2": null}}
```

- `game_mmrs` is a partial update: only the listed games change. `null` or `0` clears a
  game (the row is deleted).
- Each key must be a known game id and each value an integer in 0–20000 or `null`.
  Anything else (`true`, `"4200"`, `4200.5`, unknown keys, a list) returns
  `400 {"error": "..."}` and writes nothing.
- The old `{"mmr": n}` is accepted only together with `mmr_game_type`. A bare `mmr`
  returns `400 {"error": "mmr requires mmr_game_type; reload the page"}`. `mmr` and
  `game_mmrs` that disagree for the same game return 400.
- `?game_type=<id>` picks the game of the response's flat `mmr` (default Dota 2).
- Each game is written as an official value (`verified_by` = the editor, `verified_at` =
  now) when the editor may verify that member's MMR, and any pending member request for
  that game becomes `superseded`. That holds even when the value is unchanged. The editor
  may not verify their own row (site superusers excepted), and a staff member's row needs
  an org admin. Otherwise the value is saved Unverified and pending requests stay. See
  [Who can review](../features/mmr-update-requests.md#who-can-review).
- A verified Dota 2 write also sets `has_active_dota_mmr` and `dota_mmr_last_verified`.
  Each changed game logs an `OrgLog` `set_mmr` entry with `game_type`, `mmr`,
  `previous_mmr`, `verified` and `source: "org_user_patch"`.
- A body with no changes returns `400 {"error": "No valid fields to update"}`.

### MMR requests

Guide and error codes: [MMR update requests](../features/mmr-update-requests.md#api).

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/users/{pk}/mmrs/` | A user's org and league MMRs with badges; pending request and last decision only for the user and staff who can review them | Any (filtered per viewer) |
| POST | `/api/mmr-requests/` | Create a request (multipart, screenshot required) | The member |
| GET | `/api/mmr-requests/mine/` | The caller's requests | Authenticated |
| POST | `/api/mmr-requests/{id}/cancel/` | Cancel a pending request | The member |
| GET | `/api/mmr-requests/{id}/screenshot/` | Stream the screenshot (`private, no-store`) | The member, reviewing staff |
| POST | `/api/mmr-requests/{id}/approve/` | Approve, optionally with `{"mmr": n}` | Reviewing staff |
| POST | `/api/mmr-requests/{id}/reject/` | Reject with `{"reason": "..."}` | Reviewing staff |
| GET | `/api/organizations/{id}/mmr-requests/` | Queue (`?status=`, `?league=`) | Org staff |
| GET | `/api/organizations/{id}/mmr-requests/pending-count/` | `{"count": n}` | Org staff |
| POST | `/api/organizations/{id}/mmr-requests/staff-set/` | Set an official MMR (multipart, screenshot optional) | Org staff |
| GET | `/api/leagues/{id}/mmr-requests/` | Queue (`?status=`) | League staff |
| GET | `/api/leagues/{id}/mmr-requests/pending-count/` | `{"count": n}` | League staff |
| POST | `/api/leagues/{id}/mmr-requests/staff-set/` | Set an official league MMR | League staff |

## Member RSVP restrictions

Guide: [Member RSVP Restrictions](../features/member-rsvp-restrictions.md). All under
`/api/organizations/{id}/`. Every endpoint needs org staff (owner, admin or staff) or a
site admin: league staff and members get `403` `{"code": "not_permitted"}`.

| Method | Path | Description |
|---|---|---|
| GET | `rsvp-restrictions/` | Active restrictions: `[{id, user_id, expires_at, created_at}]`. No reasons. |
| GET | `members/{user_id}/rsvp-restrictions/` | `{active, history}`. Each row: `{id, user_id, reason, created_at, created_by, expires_at, lifted_at, lifted_by, active}`, newest first. `404` when the user is not a member. |
| POST | `members/{user_id}/rsvp-restrictions/` | Body `{"reason": str, "expires_at"?: datetime \| null}`. `reason` is 1-500 characters; `expires_at` must be in the future. Logs OrgLog `add_rsvp_restriction`. `201` with the row; `409` `{"code": "restriction_active"}` when one is already active. |
| POST | `members/{user_id}/rsvp-restrictions/{restriction_id}/lift/` | Lifts it. Logs OrgLog `lift_rsvp_restriction`. `200` with the row; `409` `{"code": "restriction_inactive"}` when it is already lifted or expired. |

`restricted_member_policy` (`ignore`, `maybe_only` or `block`, default `ignore`) is on
the event, series and organization defaults payloads. A refused signup carries the
`rsvp_restricted` reason with `rule` `rsvp-restricted-maybe-only` or
`rsvp-restricted-block` and `params: {"policy", "expires_at"}`.

## Member proof validation

Guide: [Steam ID and Proof](../features/events/proof-requirements.md).

| Method | Path | Description |
|---|---|---|
| POST | `/api/organizations/{id}/members/{user_id}/proof/` | Body `{"metric": "mmr" \| "rank_medal" \| "battlecup_tier", "valid": bool, "event_id"?: int, "screenshot"?: str}`. Org staff, or event staff of `event_id` for a member signed up to it; never your own proof (site admins excepted). Returns each metric's validation time or null. `400` bad body or nothing to validate, `403` not permitted, `404` not an active member, `409` the screenshot changed. |

## Organization Settings

Guide: [Organization Settings](../features/organization-settings.md). Sign-up records: [Signup Ledger: Records API](../features/events/signup-ledger.md#records-api).

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/organizations/{id}/settings/` | `{organization, staff_override_policy, staff_override_warning_codes, available_warning_codes: [{code, label}], signup_record_retention_days, signup_record_min_retention_days, updated_at}`. Creates the row with defaults on first read. | Org admin |
| PATCH | `/api/organizations/{id}/settings/` | Partial body with `staff_override_policy` (`silent` \| `confirm` \| `block`), `staff_override_warning_codes` (list of codes; duplicates removed, stored in canonical order, empty list allowed) and/or `signup_record_retention_days` (`null` to keep forever, or whole days from `signup_record_min_retention_days` to 36500). Logs an `OrgLog` `update` entry when something changed. Returns the row. | Org admin |
| GET | `/api/organizations/{id}/signup-records/` | One sign-up record per event and member, `{organization, count, results}`. Filters `since`, `until`, `series`, `event`, `user`; `format=csv` downloads the CSV. 400 `too_many_records` above `SIGNUP_RECORDS_MAX_ROWS`. Session login only, 10 requests a minute. | Org staff |
| GET | `/api/organizations/{id}/signup-ledger/` | Raw ledger entries, oldest first, in the cursor envelope (`cursor`, `page_size`) with the same filters. Session login only, shares the records throttle. | Org staff |
| GET | `/api/internal/signup-records/?organization={id}` | Same as the org records endpoint, for BI tools. | Internal token |
| GET | `/api/internal/signup-ledger/?organization={id}` | Same as the org ledger endpoint. | Internal token |
| POST | `/api/internal/signup-records/purge/` | One purge pass over the organizations with a retention period, from the optional body `{"resume_org_id": <id>}` on; at most 20 seconds of deletion, and at least one batch when anything has expired. Returns `{purged, organizations, events, skipped_unknown_end, per_org, more, resume_org_id}`. Called by the nightly beat task. | Internal token |

"Org admin" means org admin, org owner or site admin; "Org staff" on the sign-up records rows adds org staff, but not league staff. Other callers get `403` with
`{"code": "not_permitted", "detail": ...}` and anonymous callers the usual uncoded
authentication error; a denied request never creates the row. An unknown organization is
`404`. An unknown policy, a non-list or non-string code entry, or an unknown code is
`400`, for example
`{"staff_override_warning_codes": ["Unknown warning code(s): x, y"]}`. A retention value below the minimum or above 36500 is `400`. Read-only and
unknown body keys are ignored. Stored codes that are no longer defined are left out of
responses.

### Organization theme

One row per organization that chose a theme; no row means the site or viewer theme.

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/organizations/{id}/theme/` | The organization's theme, or `"theme": null`. Never creates a row. `404` for an unknown organization. | No |
| PUT | `/api/organizations/{id}/theme/` | Replaces the whole theme and returns the GET shape. Logs an `OrgLog` `update` entry (`{"area": "theme", "changed_fields"}`) when something changed. | Org admin |
| DELETE | `/api/organizations/{id}/theme/` | Clears the theme and returns `"theme": null`. No error when there is none. | Org admin |

```json
{
  "organization_pk": 12,
  "theme": {
    "base": "aegis",
    "primary": "#c2410c",
    "accent": null,
    "background_tint": null,
    "radius": "small",
    "heading_font": null
  }
}
```

The `PUT` body is the `theme` object. Only `base` is required; a field that is `null` or
missing uses the base theme's own value.

| Field | Values |
|-------|--------|
| `base` | `neon`, `slate`, `aegis`, `tidal` |
| `primary`, `accent`, `background_tint` | `#rrggbb`, stored in lower case |
| `radius` | `square`, `small`, `medium`, `large`, `round` |
| `heading_font` | `system`, `inter`, `sofia-sans-extra-condensed`, `nunito` |

An unknown field or value is `400`, without repeating the input:

```json
{
  "error": "Some theme settings are not valid.",
  "code": "invalid_theme",
  "errors": { "primary": "Use a colour like #1a2b3c." }
}
```

An unknown field, or a body that is not an object, is reported under `non_field_errors`.

The public server-rendering payloads (`/ssr/`) of organizations, leagues, events,
tournaments and hero drafts always carry `org_pk` and `org_theme`, both `null` when there
is no organization. `org_theme` is the same object as `theme` above. A tournament without
a league organization uses the organization of its latest source event.

## Discord Install Tiers and Permission Diagnostics

Discord IDs and permission bitmasks are decimal strings.

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/discord/organizations/{id}/install-link/?tier=base` | Signed install URL. `tier` defaults to `base`; `server_management` requests management permissions and requires an organization roster admin or owner to generate the DraftForge link. Site-admin status alone does not pass this gate. Unknown tier: 400 `invalid_tier`; missing matching OAuth credentials: 503 `install_configuration`. |
| GET | `/api/discord/install/callback/` | Exchanges the authorization code with Discord and binds only the returned guild. A conflicting query `guild_id` is rejected. For an already connected org, the management tier locks the selected server and rejects a different exchanged guild with `server_mismatch`; the base tier still permits intentional switching. Redirects with `discord=connected` (plus `tier=server_management` on upgrade), or an error such as `exchange_failed` or `invalid_server`. |
| GET | `/api/discord/organizations/{id}/roles/` | Role metadata includes `permissions` (decimal string) and `above_bot`. Unknown bot hierarchy is conservatively marked above the bot. `?refresh=true` refreshes roles and hierarchy snapshots. |
| POST | `/api/discord/organizations/{id}/permission-checks/` | Organization staff event-preview checks. Management action kinds are rejected. |
| GET / POST | `/api/events/{id}/permission-checks/` | Saved or draft event checks. Management action kinds are rejected. |

Successful installs clear the cached guild name, bot access and permission snapshots.
The management tier requests Discord permissions; completing authorization does not
prove every requested permission was granted. Users can edit the external authorization
URL or decline permission bits in Discord, so the roster gate controls DraftForge's
management-link generation, not Discord's consent UI. Recheck effective permissions;
never trust the callback's unsigned `permissions` query parameter.

For a known guild, the link also requests the current bot integration role's observed
non-Administrator permissions, to reduce accidental removal during reauthorization.
A bounded snapshot identifies that role by `tags.bot_id`; arbitrary member roles and
roles belonging to other bots are not copied. Missing or failed observations add no
bits, and preservation never introduces Administrator. This describes the request,
not a guarantee that Discord adds to or preserves existing permissions. The callback
invalidates permission snapshots so later diagnostics observe actual server state.

The tier does not configure roles, synchronize rosters or enable channel management.
Use the server-management settings API below for that. See [permission diagnostics](../features/events/discord-permissions.md)
for supported actions and internal management profiles.

### Discord server management settings

All paths are under `/api/discord/organizations/{id}/server-management/`. Reads need
organization staff access. Writes need an organization roster owner or admin; site-admin
status alone does not pass. Writes return `409 unverified_guild` until the management
tier verifies the org's server, and `409 stale_config` once the org's Discord server
changes (reset first). Request bodies are validated by pydantic models with unknown
fields rejected (`400 invalid_request`, field paths in `missing`). Errors use
`{detail, code, ...}`; the generated binding is
`frontend/app/features/discord-server-management/api.generated.ts`
(`just py::gen-discord-server-management-api`).

| Method | Path | Description |
|---|---|---|
| GET | `` | Config: state, verified guild, both role slots (name, origin, permissions), categories, sync status, roster link preview, setup checklist and `viewer.can_manage`. |
| PATCH | `` | Body `{enabled?, admin_role_name?, staff_role_name?, admin_permissions?, staff_permissions?}`. Enabling needs a verified guild, both roles and an active category (`409 setup_incomplete`); disabling moves to `revoking`. Renames edit the bound Discord role first. Permission names outside the manageable overwrite set return `400 invalid_permissions`. |
| POST | `roles/` | Body `{which: admin\|staff, mode: create\|adopt, role_id?, clear_permissions?, confirm?}`. Creating makes a new Discord role. Adopting reads the live server and refuses managed roles, roles above the bot, roles bound to any other slot or org (`role_in_use`), roles with an open revocation from another org (`role_being_revoked`), deny or outside overwrites, or server-wide permissions unless `clear_permissions`. The caller's linked Discord member must be able to manage the role. Without `confirm`, returns `409 confirm_required` with the current holder count. A replaced role is queued for revocation. |
| POST | `categories/` | Body `{mode: create\|adopt, name?, channel_id?, confirm?}`. At most 5 active or removing categories. Adopting requires the caller's Discord authority over the category (view, manage channels, manage roles); the authorized permission mask is what that caller holds, and private or unauthorized children are excluded. Without `confirm`, lists exclusions, replaced overwrites and unauthorized bits. |
| PATCH | `categories/{cat_pk}/` | Body `{lobby_channel_id}` (a voice channel inside that category, or `null`). |
| DELETE | `categories/{cat_pk}/` | Marks the category `removing`; a missing one is dropped. `?delete_channel=true` deletes a DraftForge-created category only when it has no channels. |
| POST | `categories/{cat_pk}/include/` | Body `{channel_id}`: include an excluded child. Needs the caller's Discord authority over that channel. |
| POST | `sync/` | Queue a sync now (`202 {sync_state: "queued"}`). Enabled or revoking state only; once per 30 s per org (`429 rate_limited` with `Retry-After`). |
| POST | `reset/` | Unbind the server: queue revocation of both roles, drop categories and return to `disabled`. |
| GET / POST | `checks/` | Permission checks for the saved config, or a POST draft `{admin_role_id?, staff_role_id?, admin_permissions?, staff_permissions?, category_ids?, refresh?}` before saving. Draft IDs must exist in the org's server. Refresh is throttled per user. |

Authentication and CSRF failures use DRF's standard `401/403 {detail}` outside the
typed domain-error envelope. Domain errors use the typed envelope, including `404 not_found` for an unknown organization or managed
category; checks validation errors also carry `errors`. Writes take the org's sync lease
for the whole request and return `409 sync_in_progress` while a sync, revocation or
another settings write holds it, before any Discord write. Live Discord authority needs
a Discord account linked through Discord login: a profile `discordId` without the
matching OAuth link returns `409 discord_account_unverified`. Roles the bot holds are
refused (`role_held_by_bot`). Each child channel needs every bit of the category mask in
the caller's authority, or it is excluded; widening is capped the same way. Private
children (`@everyone` denied View Channel) are skipped on every sync unless included
through `include/`, which records an explicit private approval.
Configuration changes record `OrgLog` entries. Discord-side authority checks read live server
state at request time; DraftForge does not trust IDs supplied in the request beyond
looking them up in the org's own verified server.

### Team voice channels

Paths are under `/api/discord/`. Each scope resolves to its owning org: a tournament's
league org (or its source event's org for league-less tournaments), or the event's org.
Events linked to a tournament act on the tournament. Callers need roster staff access to
that org (owner, admin or staff; site-admin status alone does not pass) plus edit access
to the tournament or event. Writes return `409 management_disabled` unless the org's
server management is enabled, and the usual `unverified_guild` / `stale_config`
conflicts when the verified server no longer matches. Categories must be active
categories of the org's own verified server; request bodies cannot name a guild.

| Method | Path | Description |
|---|---|---|
| GET | `tournaments/{id}/discord-channels/`, `events/{id}/discord-channels/` | Teams with linked-member flags, channel records, active categories, lobby and the running job. |
| POST | same | Body `{category_id, create_lobby?}`. Claims one record per team (team-sized `user_limit`) and an optional lobby, then queues creation. `202 {job_id}`. |
| DELETE | same | Queue removal of the scope's DraftForge-created channels. `202 {job_id}`. |
| POST | `.../discord-channels/move/` | Body `{direction: to_teams\|to_lobby}`. Moves linked team members already in voice inside a managed category. `409 no_lobby` without a lobby. `202 {job_id}`. |
| GET | `discord-jobs/{job_id}/` | Job status with a per-member move report or per-channel outcomes; the requester or org staff only. |

One job runs per scope (`409 job_in_progress`). Jobs snapshot the management record, guild and sync generation; a reset, replacement, server switch or config change fails the job closed. Workers check that epoch, their org lease and the active categories before every Discord write. Workers hold the org's sync lease while
creating, removing or moving, so role sync and channel writes never interleave. Only
recorded channel IDs are ever deleted, and only after a live read shows the same voice
channel in the same guild under its recorded managed category, not excluded and not
newly private without approval, and a fresh bot occupancy report (bots included) shows
it empty. Unknown, stale or implausibly future occupancy defers deletion; worker freshness is
2 minutes with 30 seconds of clock-skew tolerance. Gateway disconnects invalidate
cached occupancy; abrupt bot loss expires through the same freshness bound. Twelve
failed attempts mark the record `abandoned`. Claims whose channel ID was never recorded are abandoned and
never matched by name or creation time; a persisted create-attempt marker prevents a
worker retry from creating a second channel after an uncertain result. Timeouts and 5xx responses keep the claim live and unresolved, blocking a new claim for that team. Moves re-read the source and destination per
member and refuse channels outside the managed categories, excluded channels and
unapproved private channels. A member's Discord ID must match their Discord OAuth
link. Queued jobs remain bound to their original organization and scope. Reopening or rescheduling reschedules occupied cleanup retries, but never cancels manual or owner-deletion intent. The hourly `cleanup-due-team-channels` beat removes
records past their deadline (6 h after an event ends, at most 2 h after it closes or is
cancelled, 6 h after a tournament is marked past, otherwise 24 h after its play date).
Event and tournament payloads carry viewer flags `discord_management_enabled` and
`can_manage_discord_channels`.

### Bot OAuth configuration prerequisite

Register the exact `/api/discord/install/callback/` redirect URI (including the site
scheme and host) on the bot application. Enable **Requires OAuth2 Code Grant** for
that application to ensure a guild-bearing code exchange. Discord documents this in
[Advanced Bot Authorization](https://docs.discord.com/developers/topics/oauth2#advanced-bot-authorization);
behavior with the setting disabled has not been validated live.

When login and bot use different applications, set the optional
`DISCORD_BOT_CLIENT_SECRET` environment setting to the bot application's OAuth secret.
The bot application ID comes from Discord's bot-authenticated `/applications/@me`
metadata, not from a decoded token or a user-provided ID. If the dedicated setting is
absent, login credentials are used only when that application ID equals
`SOCIAL_AUTH_DISCORD_KEY` (the existing `client_id` environment setting).
Otherwise the install-link endpoint refuses to redirect with `install_configuration`.
A rejected dedicated secret never falls back to unrelated login credentials.
The exchange is one bounded HTTP request without bot-global rate limiting or retries;
a rate limit or network failure redirects as `exchange_failed`, allowing a fresh attempt.


## Organization Locked Features

Guide: [Organization Locked Features](../features/organization-locked-features.md).

**Denials.** Feature and role denials return `403` with a `code`:
`{"code": "feature_locked", "detail": ...}` when the feature is locked and
`{"code": "not_permitted", "detail": ...}` when the role check fails. Anonymous callers
get the usual uncoded authentication error on the feature-switch and promoter endpoints,
and on org-admin contributions endpoints when the feature is unlocked. Only the
contributions, promotion and conduct endpoints (which allow anonymous access) check
`feature_locked` before authentication. Validation errors are `400`. Objects named by pk in the URL or body are
looked up within the URL's organization; a pk from another org is `404` (or `400` for a
body field).

### Feature switches and promoters

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/organizations/{id}/features/` | Every feature row: `[{feature, enabled, notes, enabled_by: {pk, username} \| null, enabled_at}]`, locked rows included | Site admin |
| PUT | `/api/organizations/{id}/features/` | Body `{"feature": "contributions" \| "promotion" \| "conduct", "enabled": bool, "notes"?: str}`. Logs `enable_feature`/`disable_feature`; first Promotion unlock seeds the starter template. Returns the rows. | Site admin |
| GET | `/api/organizations/{id}/promoters/` | List promoters (user objects) | Org admin, Promotion |
| POST | `/api/organizations/{id}/promoters/` | Body `{"user_id": int}`. Creates the `OrgUser` if missing, logs `add_promoter`. `400` if already a promoter. | Org admin, Promotion |
| DELETE | `/api/organizations/{id}/promoters/{user_id}/` | Remove a promoter, logs `remove_promoter`. `400` if not a promoter. | Org admin, Promotion |

### Contributions

All under `/api/organizations/{id}/contributions/`, all gated on Contributions.
`period` is `all` (default) or `YYYY-MM`, a calendar month in the org's timezone (UTC if
invalid).

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `leaderboard/?period=` | `{period, total, rows_visible, rows, own_row}`. `rows` is empty unless the viewer passes `can_view_org_members`; `own_row` is the viewer's row, or `null` without entries. | Anyone |
| GET | `members/{org_user_pk}/?period=` | `{member, totals, monthly, entries}` for one member. Entries carry `reason` only for org staff and above; never promo recipients or text. | Own row, or `can_view_org_members` |
| GET | `point-values/` | `[{kind, points, default, is_default}]` for `promo_message`, `event_host`, `event_helper` | Org admin |
| PUT | `point-values/{kind}/` | Body `{"points": int 0-1000 \| null, "apply_to_past"?: bool, "since"?: "YYYY-MM-DD"}`. `null` resets to the default. `apply_to_past` rescores existing entries of that kind (from `since` if given). Returns `{kind, old, new, changed}`. Logs `set_point_value` and `rescore`. | Org admin |
| GET | `entries/?period=&kind=&member=&limit=&offset=` | Full ledger, newest first, `{count, limit, offset, results}`; `limit` 1-500, default 100 | Org admin |
| POST | `entries/` | Manual award. Body `{"user_id", "points": 1-1000, "reason": max 500, "date": "YYYY-MM-DD", "event_id"?: int \| null}`. `201` with the entry. | Org admin |
| PATCH | `entries/{entry_pk}/` | Edit a manual award (any of `points`, `reason`, `date`, `event_id`). `400` for non-manual entries. | Org admin |
| DELETE | `entries/{entry_pk}/` | Delete a manual award. `204`; `400` for non-manual entries. | Org admin |

### Promotion

All under `/api/organizations/{id}/promotion/`, all gated on Promotion. "Promoter" means
promoter, org staff, admin, owner or site admin.

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `placeholders/` | `[{key, description}]`, the fixed placeholder list | Promoter |
| GET | `templates/` | `[{id, name, body, updated_at}]` | Promoter |
| POST | `templates/` | Body `{"name", "body": max 2000}`. `201` with the template plus `warnings` (unknown placeholders, stray braces). | Org staff |
| PATCH | `templates/{template_pk}/` | Edit a template; returns it with `warnings` | Org staff |
| DELETE | `templates/{template_pk}/` | Delete a template. `204`. | Org staff |
| GET | `events/` | Promotable events (`upcoming`, `signups_open`): `[{id, name, scheduled_at, ends_at, state, signups_open_at, game_type}]` | Promoter |
| GET | `events/{event_id}/candidates/?source=&n=&days=&hide_signed_up=&hide_messaged=&q=&min_mmr=&max_mmr=` | Candidates for `source` `recent` (last `n` past tournaments, default 3, clamped 1-10), `active` or `discord` (last `days`, default 30, clamped 1-90). `min_mmr`/`max_mmr` (0-20000, inclusive, min ≤ max) filter on the org's MMR for the event's game and drop players without one. All filters run before the 200-row cap on `discord`. `{source, n, days, game_type, min_mmr, max_mmr, rows}`; each row has the player, `mmr` (null when unset), tournaments played or activity time, `signed_up`, `earning_send_exists` and `last_messaged` (with `can_undo`). Each row also has `contact_recorded` (a local send or an external contact exists) and `external_contact` (`{source: "contact_log", recorded_at, delivery_verified: false, can_undo: false}` or `null`); `last_messaged` stays local-only. The response adds `contact_sync: {configured, last_receipt_imported_at, warning}`, where `warning` is `history_may_be_incomplete` when the org is bound; `hide_messaged` also hides players with an external contact. See [promotion contact sync](../features/promotion-contact-sync.md). Never creates accounts. | Promoter |
| POST | `events/{event_id}/render/` | Body `{"template_id", "recipient_id"}`. Returns `{text, warnings, will_earn}`. | Promoter |
| POST | `events/{event_id}/sends/` | Mark sent. Body `{"template_id"?: int \| null, "recipient_id", "text": max 4000}`. `201` with `{id, earns_points, points_awarded, sent_at, writeback}`; `points_awarded` is `null` while Contributions is locked. `writeback` is the send's outbox summary for the external contact log `{state, reason, delivery_id}`; only `state: "applied"` means the external contact log stored it. `400` if the event is not promotable or the recipient is outside the pool (checked at N=10), unlinked from Discord or the sender. `409 {"code": "contact_already_recorded"}` if an external contact for this recipient and event is recorded. Every send, earning or not, gets its own outbox receipt. | Promoter |
| DELETE | `sends/{send_pk}/` | Undo a send and its ledger entry. `200` with `{writeback}`: undo cannot unsend the DM, so its outbox receipt stays and can still be dispatched. | Its sender while still a promoter, or org staff |

### Conduct

All under `/api/organizations/{id}/conduct/`, all gated on Conduct. Guide:
[Organization Conduct](../features/organization-conduct.md). Show rates are floats
rounded to 3 decimals; settings decimals are floats, and PATCH accepts numbers or
strings. "Event staff" means `has_event_staff_access`: org staff, or league staff of the
event's league. The event must belong to the URL's org, else `404`.

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `leaderboard/` | `{rows_visible, rows: [{member, show_rate, counted_events, rank}], new_members: [{member, counted_events}], own_row}`. Ranked rows are members with at least `min_events` counted events, sorted by show rate, then counted events, then name; `new_members` lists those with 1 to `min_events - 1`. `rows` and `new_members` are empty unless the viewer passes `can_view_org_members`. `own_row` is `{member, show_rate, counted_events, status, rank \| null}` for an org member, else `null`. No no-show counts. With the ranking private, a non-staff member gets `rows_visible: false` and only `own_row`; a non-member gets `not_permitted`. | Anyone if the ranking is public; otherwise org staff, or own row for members |
| GET | `members/{org_user_pk}/?limit=&offset=` | `{member, show_rate, status, counted_events, weighted_events, totals: {attended, no_show, late_cancel, excused}, history}`. `history` is newest first (`limit` 1-200, default 50): `{event_id, event_name, event_starts_at, outcome, source, committed, finalized, voided, weight}`, plus `reason` and `set_by` for org staff. `event_id` is `null` once the event is deleted. Independent of the public ranking setting. | The member themselves, or org staff |
| GET | `settings/` | Every setting plus `defaults: {field: value}`. Never creates the settings row. | Org admin |
| PATCH | `settings/` | Any subset of the settings. Ranges are checked, `max_age_days` must stay at least `half_life_days` (against the stored value when only one is sent), and unknown fields are `400`. Creates the row on first save, logs OrgLog `update` with `{"area": "conduct_settings", "changed_fields"}`. Returns the GET shape. | Org admin |
| GET | `events/{event_id}/attendance/` | `{event_id, state, finalized_at, editable, editable_reason, rows}`. Each row: `{member, org_user_pk, signup_status, outcome, source, committed, virtual, finalized, voided, flag, set_by, reason, show_rate, status}`. Before finalize, expected members without a stored outcome appear as `virtual` rows (`pending`, source `default`); the GET writes nothing. `flag` is `null`, `roll_call_unconfirmed` or `dropped_unattributed`. `editable` is `false` before roll call, for cancelled events and for completed events that were never tracked. | Event staff |
| PUT | `events/{event_id}/attendance/` | Body `{"changes": [{"org_user_pk": int, "outcome": str}], "reason": str}`. `outcome` is `attended`, `no_show`, `late_cancel` or `excused`; `reason` is 3-500 characters and covers the batch. A walk-in uses `{"user_pk": int, "outcome": "attended"}` instead of `org_user_pk`. An expected member whose row has `org_user_pk: null` (a legacy sign-up with no org membership) is sent by `user_pk` with any outcome; the membership is created. Logs one OrgLog `set_attendance` per changed row. Returns the GET shape. `400` for an empty or duplicate batch, a bad outcome or reason, a member from another org, or a non-editable event; nothing is written. | Event staff |
| GET | `events/{event_id}/forecast/` | `{seat_holders, expected, low, high, waitlisted, pending_approval, capacity, expected_open_seats, new_members, members}`. `low`/`high` is the 80% range. `members` maps every seat-holding, waitlisted or tentative signup's **user** pk to `{show_rate, status, tier, deferred}`; `tier` is `ok`, `back_of_line`, `require_approval` or `block`. | Event staff |

`conduct_finalized_at` on the event payload is set when the event's outcomes are
finalized or voided; see [Events: Attendance outcomes](../features/events.md#attendance-outcomes).
With Block enabled, `POST /api/events/{id}/signup/` refuses a blocked member with `400`
`{"error": "Your attendance record in this organization is below what it requires for self sign-up. Ask an organizer to add you.", "reasons": [...]}`,
where `reasons` holds the `conduct_below_threshold` reason with `severity: "block"`,
`rule: "conduct-block"` and `params: {"tier": "block"}` (see
[Signup requirements](#signup-requirements)). Staff placements of the same member are
held as pending approval instead.

### Leadership

All under `/api/organizations/{id}/leadership/`, all gated on Leadership. Guide and the
full endpoint table: [Organization Leadership](../features/organization-leadership.md#api).
Every lookup is scoped to the URL's org (`404` otherwise). Refusals carry
`{code, detail}`: `review_window_closed` (409), `snapshot_voided` (409), `not_in_pool` (403), `review_moderated`
(403), `invalid_scores` (400), `reason_required`
(400), `not_moderated` (409), `trait_in_use` (409), `not_permitted` (403),
`cannot_release_own_reviews` (403), `release_not_required` (409), `already_released`
(409), `window_open` (409), `not_enough_reviews` (409), `nothing_to_release` (409),
`would_release_own_results` (409, settings PATCH), `not_found` (404). Event reviews, void, restore and
release are open to org staff and above (`has_org_staff_access`); settings and trait
writes stay with org admins. Nobody moderates or releases their own captain entry:
void and restore on a review of yourself return the same `404` as a missing review.

Raters read their own reviews, open and closed, from `reviews/mine/`. While the feature
is unlocked, `GET /api/events/{id}/` adds `can_review_captains` and
`pending_captain_reviews` (captains the signed-in member can still rate on that event);
they are computed per viewer after the cached payload. Review `PUT`/`DELETE` are
throttled per user. Leaderboards (`rating`, `points`, `rating.<trait>`) go through the
[standing endpoints](#organization-standing).

`GET review-dm-preview/` returns `{"messages": [...]}` for organization admins. Each sample uses the organization’s active traits and review window with a fictional captain and event. More than five traits produce a second message. The preview also works while sending is disabled.

`GET/PATCH settings/` includes `review_dms_enabled` (default `false`) and
`captain_feedback_visible` (default `true`). While `captain_feedback_visible` is off,
a captain's own `members/{org_user_id}/` summary and own entry in
`events/{event_id}/reviews/` carry `feedback_private: true` with the review-derived
fields `null` (`reviews` is nullable), and leaderboards plus `standing_tracks[]` carry
`own_private: true` for that viewer. See
[Private captain feedback](../features/organization-leadership.md#private-captain-feedback).

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/organizations/{id}/leadership/events/{event_id}/release/` | Release an event's captain review results when the org requires staff release. Body `{"captains": [org_user_id, ...]}` (1–64 ids, all or nothing) or `{}` (every pending captain except your own). `200 {"released": [ids], "skipped": [{"org_user_id", "code"}]}` (skip codes: `own_snapshot`, `voided`, `window_open`, `not_enough_reviews`, `already_released`); `400` malformed body, `403 not_permitted` / `cannot_release_own_reviews`, `404` event or captain not in the org, `409 release_not_required` / `already_released` / `window_open` / `not_enough_reviews` / `snapshot_voided` / `nothing_to_release` |

### Event voice presence

Both methods require event operator access (organization or league staff, host or helpers).

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/events/{id}/voice-presence/` | Returns `feed` with guild and channel heartbeat ages (seconds, or null), `voice_channel_id` and `presences` with user IDs, source, present flag and feed timestamps. |
| POST | `/api/events/{id}/voice-presence/` | Body: `{"user_id": int, "present": bool, "reason": str}`; reason is required, stripped, 1–500 characters. Returns `presence`, `ledger_entry_id`, `confirm` (result or null). 400 `invalid` or `not_signed_up`; 403 for non-operators; 404 for an unknown event or user. |

See [Voice presence](../features/events/roll-call.md#voice-presence) for confirmation and manual-pin rules.

### Internal

Every `/api/internal/` route requires `X-Internal-Token` and a caller address in
`INTERNAL_SERVICE_ALLOWED_IPS` (default: loopback and the RFC 1918 ranges).

The caller address is the TCP peer, unless the peer is in
`INTERNAL_SERVICE_TRUSTED_PROXIES` (comma-separated IPs/CIDRs, default: the same loopback
and RFC 1918 ranges, which cover the nginx container and Traefik pods). From a trusted
proxy, the backend walks `X-Forwarded-For` from the right, skips trusted entries and uses
the first one left; if every entry is trusted, it uses the right-most. Clients can put
anything in their own `X-Forwarded-For`, but nginx (`$proxy_add_x_forwarded_for`) and
Traefik append the peer they saw, so a spoofed left-most `127.0.0.1` is ignored. Leaving
the variable empty keeps the defaults: trusting no proxy would make every request through
nginx look like it came from nginx's private address.

Production runs behind Cloudflare, so nginx's peer is a Cloudflare edge, not the caller.
`nginx/default.template.conf` lists Cloudflare's published ranges in `set_real_ip_from` and
sets `real_ip_header CF-Connecting-IP`, which Cloudflare always overwrites. For requests
from those edges nginx replaces `$remote_addr` with the real caller before appending it, so
an external caller such as dota_lobby is matched by its public egress address. Without
that, the right-most entry would be the edge and every external call would get `403`.
Do not add Cloudflare's ranges to `INTERNAL_SERVICE_TRUSTED_PROXIES` instead: a Cloudflare
Worker connects from those ranges with an `X-Forwarded-For` of its choosing. When
Cloudflare publishes new ranges (<https://www.cloudflare.com/ips/>), update the nginx list.
A CDN or load balancer in front of Traefik needs the same treatment there; otherwise block
`/api/internal` at the edge (the Helm chart's `ingress.blockInternalApi`).

Voice feed routes require `X-Internal-Token` and an allowed source IP. Logical outcomes are 200; invalid payloads are 400, unauthorized calls are 401/403. IDs are strings of 1–20 digits.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/internal/discord/voice/watched-channels/` | Returns `channels` (`guild_id`, `channel_id`, `event_ids`), `ttl_seconds` (60), `available`. |
| POST | `/api/internal/discord/voice/state/` | Body: `guild_id`, `discord_user_id`, nullable `before_channel_id` and `after_channel_id`. |
| POST | `/api/internal/discord/voice/snapshot/` | Body: `guild_id`, `channels` (`channel_id`, `member_ids`), optional `missing_channel_ids`. Maximum 100 channels and 5000 member IDs per channel; duplicate member IDs are collapsed. |

Both POSTs return `success`, `detail`, and counts (`events`, `joined`, `left`, `confirmed`, `unknown_users`, `not_signed_up`). A snapshot refreshes heartbeat only after each visible channel has applied; missing channels are not cleared.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/internal/events/{id}/auto-close/` | Used by `cleanup_stale_events` (X-Internal-Token). Closes to `completed` from `roll_call`/`in_progress`, or `cancelled` from `upcoming`/`signups_open`. `200 {"closed": true, "state"}` when it closed the event, `200 {"closed": false, "state"}` when it was already terminal or lost the race, `400` for other states, `404` if missing. |

Discord DM ledger and leadership review DM routes use the same internal token and
IP allowlist. Ledger rows are described in
[Discord DM Ledger](../development/discord-dm-ledger.md).

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/internal/discord/dms/claim/` | Claim a ledger row before a DM: `kind`, `idempotency_key`, `claim_token`, `discord_user_id`, optional `recipient_user_id`, `organization_id`, `subject_type`, `subject_id`, `tournament_log_id`, `context`, `has_components`, `initial_status` (`skipped_*` only). `201 {id, status, attempts}` new row, `200` same body when granted on an existing row, `409 {id, status}` not granted, `400 invalid_request` |
| POST | `/api/internal/discord/dms/{id}/sending/` | Body `{claim_token}`. Marks the row as sending right before the Discord POST. `204`; `409` wrong token or not pending |
| POST | `/api/internal/discord/dms/{id}/finalize/` | Body `{claim_token, status, error_class?, discord_channel_id?, discord_message_id?, http_status?, error_code?, error?}`. `200 {id, status}` (also on a repeat with the same token and status), `409` conflict, `404` missing, `400` pending status or bad body |
| POST | `/api/internal/discord/dms/click/` | Body `{discord_message_id, discord_user_id}`. Counts a component click on a DM. Always `204` |
| POST | `/api/internal/discord/leadership/review-click/` | A leadership review DM button click: `discord_user_id`, `discord_message_id`, `discord_channel_id`, `interaction_id`, `snapshot_id`, `trait_id`, `score`. `200 {message, ephemeral}` (the re-rendered message and/or a private reply); 30 a minute per Discord user |
| POST | `/api/internal/leadership/review-dms/plan/` | Body `{event_id, snapshot_ids}` (up to 500). Returns the review DMs to send for those snapshots, rendered |

No ledger endpoint returns Discord channel or message ids.

Event endpoints added with these features (`complete/`, `staff/`, `stale_before`) are
listed in [Events: API Endpoints](../features/events.md#api-endpoints).

### Signup requirements

`POST /api/events/{id}/signup/` (body `{"intent": "rsvp" | "tentative", "profile": {...}}`,
or `{"intent": "rsvp", "on_behalf_of": <user id>}` to sign up another member; see
[On-behalf Sign-ups](../features/events/on-behalf-signups.md#api))
checks the event's requirements when it decides the signup status. On an
auto-approve event a player who misses one is held as `pending_approval`; on a
manual-approval event every signup waits for staff anyway. Either way the signup
records what was missing at that check in `unmet_requirements`, a list of codes.
The signup response and `GET /api/events/signups/?event={id}` return the codes to
the player who owns the signup and to event staff; everyone else gets `[]`. The
codes are refreshed when the player updates their profile, and cleared when staff
approve the signup.

| Code | Meaning |
|------|---------|
| `steam_id_missing` | "Require Friend ID" is on and the player has no Friend ID (`steam_account_id`) |
| `mmr_unverified` | The event requires verified MMR and the player's MMR is not verified |
| `profile_incomplete` | The event requires a complete profile and the player's is not |
| `dota_rank_undeclared` | The event has Dota rank gates and the player never declared a rank |
| `rank_type_disallowed` | The declared rank type (active, previous, Battle Cup) is not accepted by the event |
| `rank_screenshot_missing` | The event requires a rank screenshot for an active rank and none is on file |
| `battlecup_screenshot_missing` | The event requires a Battle Cup screenshot and none is on file |
| `below_min_mmr` | The player declared an active rank whose MMR is missing or below the event's minimum |
| `conduct_below_threshold` | Conduct's Require approval (or Block) is on and the player's show rate is below its threshold |

New games add codes through the backend eligibility registry
(`events/eligibility/`, one module per check under `checks/`); the frontend labels live in
`frontend/app/components/events/unmetRequirements.ts` and show unknown codes as-is.

#### Friend ID at signup

The signup checks the Friend ID before admission (see
[Checking stored IDs at signup](../features/steam-friend-id.md#checking-stored-ids-at-signup)).
A Friend ID error adds `code` and `"field": "steam_account_id"` to the error body:

| Status | `code` | When |
|--------|--------|------|
| 400 | `steam_account_not_found` | Steam has no account with the typed or stored ID. The body also carries `reasons` with one `steam_account_not_found` reason, as for any refusal |
| 400 | `invalid_friend_id`, `friend_id_already_set`, `duplicate_friend_id` | The typed ID is not a valid number, a different ID is already set, or another account holds it |
| 429 | `steam_lookup_rate_limited` | The member typed too many IDs this hour |
| 503 | `steam_unreachable_recheck` | The member re-entered a flagged ID and Steam couldn't be reached |

The 201 body is the signup plus:

| Field | Type | Description |
|-------|------|-------------|
| `friend_id_notice` | string \| null | Set when the member was admitted but Steam couldn't be reached to confirm their Friend ID |
| `user_steam` | object | The member's Friend ID state after the signup: `steam_account_id`, `steam_account_exists_checked`, `steam_account_not_found` |

Signup rows (`EventSignupSerializer`) carry `friend_id_status`: `"not_found"`,
`"unconfirmed"` or `null`. It is set only for viewers who see eligibility (the member and
event staff) and only on events that need a Friend ID.

### Staff placement

Event staff only (`has_event_staff_access`, otherwise an empty `403`, checked before the
body is read). These endpoints use the
[staff override contract](../development/staff-overrides.md#staff-placement).

| Method | Endpoint | Body |
|--------|----------|------|
| POST | `/api/events/signups/{id}/place/` | `{roster_key, list, seat_id?, force_main?, reason?, acknowledged_codes?}` |
| POST | `/api/events/signups/{id}/approve/` | `{reason?, mmr?, acknowledged_codes?}` |
| POST | `/api/events/roster-seats/{id}/grant/` | `{signup_id, reason, acknowledged_codes?}` |

`place/` fields:

| Field | Type | Notes |
|-------|------|-------|
| `roster_key` | string | Required; a roster key on this event (slug, at most 32 characters) |
| `list` | `"main"` \| `"fill"` \| `"seat"` | Required. `fill` is the roster's Waitlist |
| `seat_id` | int | Required for `seat`, refused otherwise; a special seat on that roster |
| `force_main` | bool | Default `false`; only with `main`. Seats the member over capacity |
| `reason` | string | Default `""`, at most 2000 characters (a prompted override needs 1 to 500) |
| `acknowledged_codes` | string[] | Default `[]`; at most 100 codes of at most 64 characters |

```json
{"roster_key": "upper", "list": "main", "force_main": true,
 "reason": "Captain asked for them on Upper", "acknowledged_codes": ["over_capacity"]}
```

| Status | Body | When |
|--------|------|------|
| 200 | The signup row (`EventSignupSerializer`, with `roster`, `placement`, `fill_tier`, `placement_locked`, `forced`) | Placed, or already there (no-op) |
| 400 | `{"error": "..."}` | Invalid body, unknown roster or seat, a seat or roster on another event, event state, a row that can't be placed, or a seated member asked into a full roster without `force_main` |
| 400 | `{"code": "override_reason_required"}` | A prompted override with no reason, or one over 500 characters |
| 400 | `{"error": "reason_required"}` | The staff reason policy needs a reason |
| 403 | empty | Not event staff |
| 404 | DRF default | No such signup |
| 409 | `{"code": "override_required", "blocked": false, "violations": [...]}` | Policy `confirm`, codes not yet acknowledged |
| 409 | `{"code": "override_required", "blocked": true, "violations": [...]}` | Policy `block` |

`approve/` and `grant/` keep their `200` bodies (`grant/` returns `{seat, signup}`) and
gain the same `409` and `override_reason_required` responses. Approve seats a Waitlist
member on the roster their skill gates pick; an awaiting-sort or out-of-range member
gets `400` "Place this member on a roster first.". A `409` on approve leaves an `mmr`
edit unsaved; the retry applies it. A Maybe granted a seat without `maybe_allowed` now
raises `maybe_special_seat` instead of a `400`.

## Leagues

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/leagues/` | List leagues | No |
| POST | `/api/leagues/` | Create league | Yes |
| GET | `/api/leagues/{id}/` | Get league details | No |
| PUT | `/api/leagues/{id}/` | Update league | League Admin |
| DELETE | `/api/leagues/{id}/` | Delete league | League Admin |

**Query Parameters (list):**

| Parameter | Type | Description |
|-----------|------|-------------|
| `organization` | int | Filter by organization ID |

**Response (detail):**

```json
{
  "id": 1,
  "name": "Spring League 2024",
  "organization": { "id": 1, "name": "DTX Gaming" },
  "admins": [{ "id": 1, "username": "admin" }],
  "staff": [{ "id": 2, "username": "staff" }],
  "tournaments": [{ "id": 1, "name": "Week 1" }],
  "seasons": [{ "id": 1, "name": "Season 1", "status": "active" }],
  "tournament_count": 4,
  "season_count": 1
}
```

## Seasons

Seasons organize tournaments within a league. A season contains a player pool (via signups), teams, and links to tournaments.

!!! info "Planned Feature"
    Seasons are a planned feature. See [Team Management & Seasons](../features/planned/team-management.md) for the full design.

### Season CRUD

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/leagues/{id}/seasons/` | List seasons for a league | No |
| POST | `/api/leagues/{id}/seasons/` | Create a season | League Admin |
| GET | `/api/leagues/{id}/seasons/{season_id}/` | Get season details | No |
| PUT | `/api/leagues/{id}/seasons/{season_id}/` | Update season | League Admin |
| PATCH | `/api/leagues/{id}/seasons/{season_id}/` | Partial update season | League Admin |
| DELETE | `/api/leagues/{id}/seasons/{season_id}/` | Delete season | League Admin |

**Request Body (create/update):**

```json
{
  "name": "Season 3",
  "number": 3,
  "status": "upcoming",
  "start_date": "2026-03-01T00:00:00Z",
  "end_date": "2026-06-01T00:00:00Z",
  "signup_deadline": "2026-02-28T23:59:59Z",
  "timezone": "America/New_York"
}
```

**Response (detail):**

```json
{
  "id": 1,
  "league": 1,
  "name": "Season 3",
  "number": 3,
  "status": "active",
  "start_date": "2026-03-01T00:00:00Z",
  "end_date": "2026-06-01T00:00:00Z",
  "signup_deadline": "2026-02-28T23:59:59Z",
  "timezone": "America/New_York",
  "member_count": 24,
  "team_count": 4,
  "tournament_count": 3,
  "created_at": "2026-02-01T00:00:00Z",
  "updated_at": "2026-02-15T00:00:00Z"
}
```

### Season Signups

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/seasons/{id}/signups/` | List all signups | League Staff |
| GET | `/api/seasons/{id}/signups/me/` | Get current user's signup | LeagueUser |
| POST | `/api/seasons/{id}/signups/` | Sign up for season | LeagueUser |
| DELETE | `/api/seasons/{id}/signups/{signup_id}/` | Withdraw signup | Owner |
| POST | `/api/seasons/{id}/signups/{signup_id}/accept/` | Accept signup | League Admin |
| POST | `/api/seasons/{id}/signups/{signup_id}/reject/` | Reject signup | League Admin |
| POST | `/api/seasons/{id}/signups/bulk-accept/` | Accept multiple signups | League Admin |

**Request Body (sign up):**

```json
{
  "note": "Prefer to play support"
}
```

**Request Body (bulk accept):**

```json
{
  "signup_ids": [1, 2, 3, 5]
}
```

**Response (signup detail):**

```json
{
  "id": 1,
  "season": 1,
  "league_user": {
    "id": 5,
    "user": { "id": 10, "username": "player1", "avatar": "https://..." },
    "mmr": 4500
  },
  "status": "pending",
  "note": "Prefer to play support",
  "signed_up_at": "2026-02-10T14:30:00Z",
  "reviewed_by": null,
  "reviewed_at": null
}
```

### Season Members

Members are derived from accepted signups. These endpoints provide convenience access.

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/seasons/{id}/members/` | List accepted members | No |
| POST | `/api/seasons/{id}/members/` | Add member directly (auto-accepts signup) | League Admin |
| DELETE | `/api/seasons/{id}/members/{league_user_id}/` | Remove member | League Admin |

**Request Body (direct add):**

```json
{
  "league_user_id": 5
}
```

**Response (member list item):**

```json
{
  "id": 5,
  "user": { "id": 10, "username": "player1", "avatar": "https://..." },
  "mmr": 4500,
  "signed_up_at": "2026-02-10T14:30:00Z"
}
```

### Season Teams

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/seasons/{id}/teams/` | List season teams | No |
| POST | `/api/seasons/{id}/teams/` | Create team | League Admin |
| GET | `/api/seasons/{id}/teams/{team_id}/` | Get team details | No |
| PUT | `/api/seasons/{id}/teams/{team_id}/` | Update team | League Admin |
| PATCH | `/api/seasons/{id}/teams/{team_id}/` | Partial update | League Admin |
| DELETE | `/api/seasons/{id}/teams/{team_id}/` | Delete team | League Admin |
| POST | `/api/seasons/{id}/teams/{team_id}/logo/` | Upload team logo | League Admin |

**Request Body (create/update):**

```json
{
  "name": "Team Phoenix",
  "captain_id": 5,
  "deputy_captain_id": 8,
  "member_ids": [5, 8, 12, 15, 20]
}
```

**Request Body (logo upload):**

Multipart form data with `logo` file field.

**Response (team detail):**

```json
{
  "id": 1,
  "season": 1,
  "name": "Team Phoenix",
  "captain": {
    "id": 5,
    "user": { "id": 10, "username": "captain1", "avatar": "https://..." },
    "mmr": 5000
  },
  "deputy_captain": {
    "id": 8,
    "user": { "id": 14, "username": "deputy1", "avatar": "https://..." },
    "mmr": 4200
  },
  "members": [
    { "id": 5, "user": { "id": 10, "username": "captain1" }, "mmr": 5000 },
    { "id": 8, "user": { "id": 14, "username": "deputy1" }, "mmr": 4200 },
    { "id": 12, "user": { "id": 18, "username": "player2" }, "mmr": 3800 },
    { "id": 15, "user": { "id": 21, "username": "player3" }, "mmr": 3500 },
    { "id": 20, "user": { "id": 26, "username": "player4" }, "mmr": 3200 }
  ],
  "logo": "/media/season_teams/team-phoenix.png",
  "created_at": "2026-02-15T00:00:00Z",
  "updated_at": "2026-02-15T00:00:00Z"
}
```

### Tournament Team Import

Import SeasonTeams into a tournament as Tournament Teams.

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| POST | `/api/tournaments/{id}/import-season-teams/` | Import teams from season | Tournament Staff |

**Request Body:**

```json
{
  "season_team_ids": [1, 2, 3, 4]
}
```

Omit `season_team_ids` to import all teams from the tournament's linked season.

**Response:**

```json
{
  "imported": 4,
  "teams": [
    { "id": 50, "name": "Team Phoenix", "season_team_source": 1 },
    { "id": 51, "name": "Team Dragon", "season_team_source": 2 },
    { "id": 52, "name": "Team Hydra", "season_team_source": 3 },
    { "id": 53, "name": "Team Kraken", "season_team_source": 4 }
  ]
}
```

!!! note "Import Behavior"
    - Tournament must have a linked season (`tournament.season` is set)
    - Import creates independent copies — changes to SeasonTeams after import do not propagate
    - Re-importing when teams already exist will error unless existing teams are removed first
    - LeagueUser references are resolved to CustomUser for Tournament Team compatibility

## CSV Import

Bulk-import users into organizations or tournaments via pre-parsed CSV data.

!!! info "Feature Documentation"
    See [CSV Import](../features/csv-import.md) for the full design.

### Organization CSV Import

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| POST | `/api/organizations/{id}/import-csv/` | Bulk-import users to org | Org Staff |

**Request Body:**

```json
{
  "rows": [
    {
      "steam_friend_id": "76561198012345678",
      "discord_id": "123456789012345678",
      "mmr": 5000
    }
  ],
  "update_mmr": false,
  "game_type": 1
}
```

- `game_type` picks which game's org MMR the `mmr` column sets (default `1`, Dota 2).
  An unknown id returns 400.
- `mmr` must be an integer in 0–20000; anything else is a per-row error and that row's
  MMR is not written.
- `update_mmr: true` also overwrites the chosen game's org MMR of existing members
  (result reason `"Deadlock MMR updated to 2500"`).

**Response:**

```json
{
  "summary": {
    "added": 2,
    "skipped": 1,
    "created": 1,
    "errors": 0
  },
  "results": [
    {
      "row": 1,
      "status": "added",
      "user": { "pk": 10, "username": "player1", "avatar": "..." },
      "created": false
    },
    {
      "row": 2,
      "status": "added",
      "user": { "pk": 50, "username": "steam_76561198099999999" },
      "created": true,
      "warning": "Steam ID already linked to different Discord ID — provided Discord ID was ignored"
    },
    {
      "row": 3,
      "status": "skipped",
      "reason": "Already a member",
      "user": { "pk": 5, "username": "existing_member" }
    }
  ]
}
```

| Summary Field | Description |
|---------------|-------------|
| `added` | Users successfully added to the organization |
| `skipped` | Users already in the organization |
| `created` | New stub users created (subset of `added`) |
| `errors` | Rows that failed to process |

### Tournament CSV Import

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| POST | `/api/tournaments/{id}/import-csv/` | Bulk-import users to tournament | Org Staff |

Same request/response format as organization import. Additional per-row fields:

| Field | Type | Description |
|-------|------|-------------|
| `team_name` | string | Optional team assignment (request) |
| `team` | string | Team name assigned (response) |

!!! note "Tournament Import Behavior"
    - Creates OrgUser in parent organization if user is not already a member
    - Adds user to `tournament.users` M2M
    - Creates Team by name if `team_name` provided and team doesn't exist
    - Groups rows with same `team_name` into the same team
    - Maximum 500 rows per import
    - The `mmr` column sets the org MMR of the **tournament's** game; a `game_type` in
      the body is ignored
    - `mmr_target: "league"` returns 400 for a non-Dota tournament (league MMR is Dota 2 only)

### CSV Import Error Responses

| Status | Condition |
|--------|-----------|
| 400 | `rows` is not a list, or exceeds 500 row limit |
| 403 | User lacks org staff access |
| 404 | Organization or tournament not found |

## Auction House

Real-time auction-based team formation with salary cap budgets and nomination rotation.

!!! info "Planned Feature"
    Auction House is a planned feature. See [Auction House](../features/planned/auction-house.md) for the full design.

### Auction CRUD

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| POST | `/api/tournaments/{id}/create-auction/` | Create auction for tournament | Org Staff |
| POST | `/api/seasons/{id}/create-auction/` | Create auction for season | League Admin |
| GET | `/api/auctions/{id}/` | Get auction state (teams, budgets, lots, current phase) | No |
| POST | `/api/auctions/{id}/pause/` | Admin pause auction | Org Staff |
| POST | `/api/auctions/{id}/resume/` | Admin resume auction | Org Staff |
| POST | `/api/auctions/{id}/abort/` | Abort auction | Org Staff |
| GET | `/api/auctions/{id}/results/` | Final results and spending breakdown | No |

**Response (auction state):**

```json
{
  "id": 1,
  "status": "bidding",
  "tournament": 5,
  "season": null,
  "config": { "budget": 2000, "min_bid": 5, "bid_timer": 20, "..." : "..." },
  "teams": [
    { "team_id": 1, "name": "Team Phoenix", "budget_remaining": 1200, "players_won": 2, "pause_count": 0 }
  ],
  "current_lot": {
    "lot_number": 5,
    "player": { "pk": 10, "username": "mid_player" },
    "nominator": "Team Dragon",
    "highest_bid": 350,
    "highest_bidder": "Team Phoenix",
    "time_remaining": 8
  },
  "remaining_pool_count": 12
}
```

**Response (results):**

```json
{
  "auction_id": 1,
  "status": "completed",
  "teams": [
    {
      "team_id": 1,
      "team_name": "Team Phoenix",
      "budget_start": 2000,
      "budget_spent": 1847,
      "players": [
        { "user": { "pk": 10, "username": "star_player" }, "cost": 800, "lot_number": 3 },
        { "user": { "pk": 30, "username": "pos4" }, "cost": 0, "lot_number": null, "fallback": true }
      ]
    }
  ],
  "lots": [
    { "lot_number": 1, "player": { "pk": 5, "username": "mid_player" }, "winning_team": "Team Dragon", "winning_bid": 650, "bid_count": 8 }
  ]
}
```

### AuctionConfig (Cascading)

Configuration inherits down: Organization → League → Season → Tournament. Null fields inherit from parent.

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/organizations/{id}/auction-config/` | Get org-level config | No |
| PUT | `/api/organizations/{id}/auction-config/` | Set org-level config | Org Admin |
| GET | `/api/leagues/{id}/auction-config/` | Get league-level config | No |
| PUT | `/api/leagues/{id}/auction-config/` | Set league-level config | League Admin |
| GET | `/api/seasons/{id}/auction-config/` | Get season-level config | No |
| PUT | `/api/seasons/{id}/auction-config/` | Set season-level config | League Admin |
| GET | `/api/tournaments/{id}/auction-config/` | Get tournament-level config | No |
| PUT | `/api/tournaments/{id}/auction-config/` | Set tournament-level config | Org Staff |
| GET | `/api/tournaments/{id}/auction-config/resolved/` | Get fully merged config | No |

**Request/Response:**

```json
{
  "budget": 2000,
  "min_bid": 5,
  "bid_timer": null,
  "bid_extension_timer": null,
  "nomination_timer": null,
  "unsold_behavior": null,
  "max_roster_size": null,
  "fallback_mode": null,
  "max_pauses_per_captain": null,
  "reconnect_timeout": null
}
```

### Auction WebSocket

**Endpoint:** `/api/auction/{auction_id}/`

Real-time bidding via Daphne WebSocket (same pattern as HeroDraft).

**Client Messages:**

| Message | Payload | Description |
|---------|---------|-------------|
| `start` | — | Admin triggers auction start |
| `nominate` | `{ player_id: int }` | Captain nominates a player |
| `bid` | `{ amount: int }` | Place bid on current lot |

**Server Events:**

| Event | Description |
|-------|-------------|
| `auction_started` | Auction state, budgets, pool |
| `nomination_turn` | Captain ID, timer |
| `nomination` | Lot details, player, opening bid |
| `bid_placed` | Team, amount, time remaining |
| `lot_sold` | Winner, price, updated budgets |
| `lot_unsold` | Auto-assigned to nominator at min_bid |
| `fallback_pick` | Team, player, team MMR |
| `captain_disconnected` / `captain_reconnected` | Team ID, pause count |
| `auction_paused` / `auction_resumed` | Timestamp, reason |
| `auction_completed` | Final results |

## Drafts (Player Draft)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/drafts/` | List drafts (site staff only) |
| GET | `/api/drafts/{id}/` | Get draft details |
| PUT | `/api/drafts/{id}/` | Update draft (e.g., change style) |
| POST | `/api/tournaments/init-draft` | Start or restart the draft for a tournament |
| POST | `/api/tournaments/draft-rebuild` | Rebuild team rosters from the draft rounds; `409 team_changes_logged` when staff changed a team (audit log) and rounds exist |
| POST | `/api/tournaments/pick_player` | Pick player for draft round |
| POST | `/api/tournaments/undo-pick` | Undo the last pick (`draft_pk`); `409 pick_is_captain` when the picked player is now the team's captain |

### Draft socket users map

The team-draft socket (`/api/draft/{id}/`, and `/api/discord/activity/team-draft/{id}/`
for the Discord Activity) sends `initial_state` on connect and a `draft_event` for each
change. Every `draft_state` carries `_users` (the tournament's users, keyed by pk) and
`_users_v`, a 16-character fingerprint of that map.

A client that can fill in a missing map announces it once per connection:

```json
{"type": "hello", "features": ["omit_unchanged_users"]}
```

After that, a `draft_event.draft_state` leaves out `_users` when its `_users_v` equals
the version of the last map this connection was sent. The client keeps the last map it
received and uses it for that state. `initial_state` always carries the full map.
Clients that never send `hello` always get `_users`. Any connection may send `hello`,
captain or not; it sends no reply, and unknown features are ignored.

If the client gets a state whose `_users_v` it has no map for, it asks for the
connection's last map:

```json
{"type": "users_request"}
```

The reply goes to that socket only:

```json
{"type": "users_map", "_users_v": "3f2a9c0d1b7e4a65", "_users": {"7": {"pk": 7, "...": "..."}}}
```

The server answers once per sent state, from memory, with no database read. A further
request gets no reply, and the next `draft_event` on that connection carries the full
`_users` again.

### Draft history

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/draft/{id}/history/` | Runs and a page of checkpoints |
| GET | `/api/draft/{id}/checkpoints/{checkpoint_id}/` | One checkpoint |

Both allow anonymous callers and are never cached. A run or checkpoint is readable from
the scope it was recorded in, as for [recorded team states](#recorded-team-states).

`history/` takes `run` (a run UUID; default the active run), `cursor` (a sequence number,
0 or more; returns checkpoints after it) and `limit` (1 to 100, default 25; out of range
is `400`, not clamped). It returns:

- `runs`: up to the 100 newest readable runs, each `{id, origin, draft_style,
  recorded_at, latest_sequence, is_active}`; `origin` is `new_run` or
  `resumed_at_rollout`;
- `run_id`, `checkpoints`, `states`, `people` and `next_cursor`.

It still works after the live draft is deleted. A run from another draft or tournament,
or one the caller may not read, is `404`.

A checkpoint has `id`, `run_id`, `sequence`, `kind` (`initialized`, `pick_committed`,
`pick_undone`, `pick_skipped`, `roster_rebuilt`), `recorded_at`, the round facts
(`round_id`, `pick_number`, `pick_phase`, `picker_id`, `drafting_team_id`, `choice_id`,
`tie_facts`), `draft_style`, `team_states` (team id to state id, `null` when that state
is not readable), the recorded `rounds` (each with `history_availability`:
`captured`, `unavailable_pre_capture` or `not_picked`), `previous_checkpoint_id`,
`superseded_checkpoint_id` and `transition`. Actor ids, reasons and log details are
never included.

`checkpoints/{checkpoint_id}/` returns `{checkpoint, states, people}`.

Live draft responses (`/api/drafts/{id}/` and the socket's `draft_state`) add
`history: {active_run_id, latest_sequence}`, and each round adds
`committed_checkpoint_id` and `history_availability`. Pick, undo and timeout broadcasts
on the draft socket (`/api/draft/<id>/`) carry the new sequence. The tournament socket's
`draft_event` carries only `draft_state: {pk}`. The channel groups are unchanged, and
older checkpoints are only loaded over HTTP.

The tournament socket (`/api/tournament/<id>/`) accepts anonymous viewers. Its
`draft_event.event` and each of `initial_events.events[]` hold only
`{pk, event_type, payload, actor, created_at}`, where `actor` is
`{pk, username, nickname, discordNickname, avatar, avatarUrl}` or `null` for system
events, and user fields outside that set are removed from `payload`. The draft socket
(`/api/draft/<id>/`) is unchanged and still sends the full actor; this shape
applies to the tournament socket only.

### Start or Restart Draft

`POST /api/tournaments/init-draft` resets the tournament's teams in place and
rebuilds the draft rounds in one transaction. Team pks never change.

**Request Body:**
```json
{
  "tournament_pk": 12,
  "draft_style": "shuffle",
  "force": false
}
```

`draft_style` (`snake`, `normal` or `shuffle`) and `force` are optional.

Teams whose captain is in the tournament's player pool are reset to their
captain: other members, drop-ins, left members and the deputy are cleared, and
draft state, points and placement return to their defaults. Teams with no
captain, or a captain outside the pool, take no part in the draft. They are
deleted when nothing references them and kept untouched otherwise. Members of
a kept team cannot be drafted, even when they are in the player pool. The
same rule applies to `draft-rebuild`, the timer and the MMR predictions: only
teams whose captain is in the pool count as draft teams.

**Responses:**

- `201`: the tournament (same shape as before) plus a `draft_reset` report:
  ```json
  {
    "draft_reset": {
      "reset_teams": [4, 5],
      "reset_team_names": [{"pk": 4, "name": "Team A"}, {"pk": 5, "name": "Team B"}],
      "dropped_teams": [
        {"pk": 7, "name": "Old Team", "reason": "captain_not_in_pool", "captain": {"pk": 52, "username": "old_cap", "...": "..."}}
      ],
      "kept_teams": [
        {
          "pk": 8, "name": "Seeded", "reason": "no_captain", "captain": null,
          "usage": [{"model": "tournament.Game", "label": "game", "label_plural": "games", "count": 1, "teams": [{"pk": 8, "name": "Seeded"}]}]
        }
      ],
      "cleared_deputies": [{"team": 4, "user": 31}]
    }
  }
  ```
  `reason` is `no_captain` or `captain_not_in_pool`. `captain` is the team's
  captain in the tournament user shape, or `null`. A kept team's `usage` lists
  the records that kept it (same shape as the 409 `usage` below).
- `400`: no team has a captain in the player pool. Nothing is changed.
- `409`: games, hero drafts, bracket slots or lobbies use the teams and
  `force` is not `true`. Nothing is changed. Resend with `"force": true` to
  reset anyway; the referencing records keep their team links.
  ```json
  {
    "error": "Teams are used by games or other records.",
    "code": "draft_reset_has_references",
    "references": {"tournament.Game.radiant_team": 2, "tournament.Game.dire_team": 2, "bracket.BracketSlot.participant": 4},
    "usage": [
      {"model": "bracket.BracketSlot", "label": "bracket slot", "label_plural": "bracket slots", "count": 4, "teams": [{"pk": 4, "name": "Team A"}, {"pk": 5, "name": "Team B"}]},
      {"model": "tournament.Game", "label": "game", "label_plural": "games", "count": 2, "teams": [{"pk": 4, "name": "Team A"}, {"pk": 5, "name": "Team B"}]}
    ]
  }
  ```
  `usage` counts distinct records per kind: a game that names a team as
  radiant, dire and winner counts once, and a hero draft counts once for both
  of its sides. `references` is the older per-foreign-key count; a record
  appears in it once per column that points at a team, so do not add it up.

The Discord draft-link DMs and the draft WebSocket events are sent only after
the transaction commits. Every rebuild broadcasts a draft event carrying the
new draft state: `draft_lobby_opened` when the timer is on, `draft_started`
otherwise. Shuffle drafts always send `draft_started` as well.

### Draft Pick (Shuffle Draft)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/tournaments/{id}/draft/pick/` | Make a draft pick |

**Request Body:**
```json
{
  "player_id": 123
}
```

**Response (Shuffle Draft with tie):**
```json
{
  "success": true,
  "tournament": { ... },
  "next_pick": {
    "captain_id": 5,
    "team_id": 2,
    "team_name": "Team Beta",
    "team_mmr": 15400
  },
  "tie_resolution": {
    "tied_teams": [
      {"id": 1, "name": "Team Alpha", "mmr": 15400},
      {"id": 2, "name": "Team Beta", "mmr": 15400}
    ],
    "roll_rounds": [
      [{"team_id": 1, "roll": 4}, {"team_id": 2, "roll": 6}]
    ],
    "winner_id": 2
  }
}
```

!!! note "Shuffle Draft"
    The `next_pick` and `tie_resolution` fields only appear for shuffle draft style.
    For snake/normal drafts, pick order is predetermined.

### Pick Player (Captain Draft)

Allows staff or the current round's captain to pick a player:

```bash
POST /api/tournaments/pick_player
Content-Type: application/json

{
  "draft_round_pk": 123,
  "user_pk": 456
}
```

!!! note "Captain Permissions"
    Captains can pick players during their turn. Staff can pick for any captain.

## HeroDraft (Captain's Mode)

Hero draft endpoints for Dota 2 Captain's Mode pick/ban phase. All endpoints require authentication.

!!! info "WebSocket Support"
    HeroDraft also supports real-time updates via WebSocket at `/api/herodraft/{draft_pk}/`.
    The WebSocket broadcasts events like `draft_created`, `captain_ready`, `roll_result`, `choice_made`, `hero_selected`, and `draft_abandoned`.

### Create HeroDraft

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/games/{game_pk}/create-herodraft/` | Create a HeroDraft for a game |

Creates a new hero draft for a game. Returns existing draft if one already exists.

**Requirements:**

- Game must have both `radiant_team` and `dire_team` assigned
- Both teams must have captains assigned

**Response (201 Created / 200 OK if exists):**
```json
{
  "id": 1,
  "game": 5,
  "state": "waiting_for_captains",
  "draft_teams": [
    {
      "id": 1,
      "tournament_team": { ... },
      "is_ready": false,
      "is_connected": false,
      "is_first_pick": null,
      "is_radiant": null
    },
    { ... }
  ],
  "rounds": [],
  "roll_winner": null
}
```

### Get HeroDraft

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/herodraft/{draft_pk}/` | Get HeroDraft details |

Returns the current state of a hero draft.

### Set Captain Ready

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/herodraft/{draft_pk}/set-ready/` | Mark captain as ready |

Marks the authenticated user's team as ready. When both captains are ready, the draft transitions to "rolling" state.

**Requirements:**

- Draft must be in `waiting_for_captains` state
- User must be a captain in this draft

**Errors:**

- `403`: User is not a captain in this draft
- `400`: Invalid state for this operation

### Trigger Roll

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/herodraft/{draft_pk}/trigger-roll/` | Trigger dice roll |

Triggers the coin flip to determine which team chooses first (pick order or side).

**Requirements:**

- Draft must be in `rolling` state
- User must be a captain in this draft

**Response:**
Returns updated draft data with `roll_winner` set.

### Submit Choice

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/herodraft/{draft_pk}/submit-choice/` | Submit first pick choice |

Submit a choice for pick order or side. The roll winner chooses first, then the other team gets the remaining choice.

**Request Body:**
```json
{
  "choice_type": "pick_order",
  "value": "first"
}
```

| Field | Type | Values |
|-------|------|--------|
| `choice_type` | string | `"pick_order"` or `"side"` |
| `value` | string | For pick_order: `"first"` or `"second"`. For side: `"radiant"` or `"dire"` |

**Requirements:**

- Draft must be in `choosing` state
- User must be a captain in this draft
- Roll winner must choose first
- Choice must not already be made

### Submit Pick

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/herodraft/{draft_pk}/submit-pick/` | Submit hero pick/ban |

Submit a hero pick or ban for the current round.

**Request Body:**
```json
{
  "hero_id": 1
}
```

**Requirements:**

- Draft must be in `drafting` state
- User must be a captain in this draft
- Must be the user's turn to pick/ban
- Hero must be available (not already picked or banned)

**Errors:**

- `403`: User is not a captain or not their turn
- `400`: Invalid state, hero already picked, or invalid hero

### List Events

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/herodraft/{draft_pk}/list-events/` | List draft events |

Returns all events for a hero draft (for audit trail and replay).

**Response:**
```json
[
  {
    "id": 1,
    "event_type": "captain_connected",
    "draft_team": null,
    "metadata": { "created_by": 1 },
    "created_at": "2024-01-01T00:00:00Z"
  },
  {
    "id": 2,
    "event_type": "captain_ready",
    "draft_team": 1,
    "metadata": { "captain_id": 1 },
    "created_at": "2024-01-01T00:00:05Z"
  }
]
```

### List Available Heroes

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/herodraft/{draft_pk}/list-available-heroes/` | List available heroes |

Returns all hero IDs that are still available (not picked or banned).

**Response:**
```json
{
  "available_heroes": [1, 2, 3, 5, 7, 8, ...]
}
```

### Abandon Draft

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/herodraft/{draft_pk}/abandon/` | Abandon draft |

Abandon a hero draft. Can be called by a captain in the draft or an admin.

**Requirements:**

- Draft must not be in `completed` or `abandoned` state
- User must be a captain in this draft OR an admin

**Errors:**

- `403`: User not authorized to abandon this draft
- `400`: Draft already completed or abandoned

## Integration API

Machine-to-machine endpoints for the adaptor. Guide:
[promotion contact sync](../features/promotion-contact-sync.md). All under
`/api/organizations/{id}/integration/v1/`. Only `Authorization: Bearer dfk_…` app tokens
are accepted (no session). Each request checks the token, its org (`404` for another
org), the operation grant (`403 operation_not_granted`), the operation's feature
(`403 feature_locked`), that the token's owner is still an org admin
(`403 not_permitted`), and the rate budget (`429` with `Retry-After`).

Requests and responses are strict JSON: bodies at most 65,536 bytes
(`413 request_too_large`), `application/json` in UTF-8 (`415 unsupported_media_type`),
no duplicate or unknown keys, at most 100 batch entries. IDs are canonical positive
decimal strings; timestamps are UTC with a `Z` and at most 6 fractional digits; dates
are `YYYY-MM-DD`.

Errors use their own envelope, not `{"detail"}`:

```json
{"error": {"code": "binding_missing", "message": "No promotion sync binding is configured for this resource.", "request_id": "<same as X-Request-ID>"}}
```

| Method | Endpoint | Description | Operation |
|--------|----------|-------------|-----------|
| POST | `contact-receipts/` | Import a range of the bound guild's external contacts, store or update each one and settle its promotion point (below). | `promotion:import` or `promotion:write` |
| GET | `contact-receipts/?event_id={id}&cursor=&limit=` | Page through one bound event's current receipt history (below). | `promotion:read` |

`promotion:import` and `promotion:write` record external contacts and award and void
promotion points; a request needing either consumes one rate-budget unit.
There is no recipients read and no contribution-totals export.

### GET contact-receipts/

`event_id` is required; `limit` is 1–100 (default 100); `cursor` is the previous
page's `next_cursor`, valid only for the same org, event and limit. Other query
parameters are rejected. The event must belong to the org and be bound.

```json
{"schema_version": 1,
 "items": [{"receipt_id": "91", "source_contact_id": "5512", "event_id": "720",
            "discord_id": "123456789012345678", "contact_method": "dm",
            "contact_reason": "invite", "recorded_at": "2026-11-20T18:04:00Z",
            "retracted_at": null, "source_revision": 2, "point_status": "holder"}],
 "next_cursor": null}
```

Items are ordered by receipt ID and include retracted receipts. This is current
history, not a change feed: edits to receipts already paged past appear only on a
re-read from the start.

### POST contact-receipts/

```json
{
  "source": "contact_log",
  "guild_id": "555000000000000001",
  "scan_started_at": "2026-11-25T10:00:00.000000Z",
  "range": {"after": "0", "through": "1234"},
  "skipped_ids": ["17", "1200"],
  "entries": [{
    "source_contact_id": "1201",
    "target_discord_id": "300000000000000001",
    "promoter_discord_id": "300000000000000002",
    "recorded_at": "2026-11-24T18:30:00.000000Z",
    "contact_date_ny": "2026-11-24",
    "contact_method": "DISCORD_DM",
    "contact_reason": "EVENT_INVITE",
    "occasion_id": "88",
    "event_date": null,
    "forced": false
  }]
}
```

- `guild_id` must match the org's binding (`403 binding_missing` without one,
  `403 binding_mismatch` for another guild).
- `scan_started_at` and `recorded_at` may be at most 5 minutes in the future.
- `range` is `null` (a probe: no entries and no skipped IDs) or `{after, through}` with
  `after < through` (`after` may be `"0"`). It promises that every external row with
  `after < id ≤ through` is either an entry or one of the 0 to 1000 `skipped_ids`. Every
  ID lies inside the range and appears once. A live stored contact inside the range that
  is in neither list is retracted, subject to the first-import grace period. Each stored
  contact retains its newest accepted `scan_started_at` (including unchanged and deleted
  observations); an older scan cannot update, reinstate or retract newer state. Newer
  committed ranges also block older scans from creating contacts the newer scan saw as
  absent; skipped IDs do not count as observed. A stale posted entry answers `unchanged`
  with its currently stored point status, or `not_applicable` when none is stored.
- `promoter_discord_id` is `null` when the adaptor could not resolve the promoter.
- `contact_method` is `DISCORD_DM`, `DISCORD_GROUP_DM` or `OTHER`; `contact_reason` is
  `EVENT_INVITE`, `FOLLOW_UP` or `GENERAL`.
- Exactly one of `occasion_id` and `event_date` is set, and `forced: true` needs an
  `occasion_id`.

Response `200`:

```json
{
  "results": [{"index": 0, "status": "applied", "point": "credited", "voided_local": true}],
  "applied": 1, "unchanged": 0, "updated": 0, "reinstated": 0, "quarantined": 0,
  "association_updated": 0, "retracted": 0,
  "credited": 1, "uncredited": 0, "duplicate": 0, "echo": 0, "voided_local": 1, "restored_local": 0,
  "max_source_contact_id": "1234"
}
```

- `status` per entry: `applied` (new), `unchanged`, `updated` (facts, a Discord ID or
  the bound event changed), `reinstated` (a retracted contact posted again) or
  `quarantined`.
- `point` per entry: `not_applicable`, `echo`, `credited`, `uncredited`, `duplicate` or
  `retracted`. `voided_local` is true when this entry voided a local promotion point.
- `retracted` and `restored_local` count contacts retracted and local points restored by
  the request. `max_source_contact_id` is the highest external ID stored for the org,
  retracted ones included, or `null`.
- `400` rejects the whole batch. `409 import_conflict_retry` means a concurrent import
  touched the same contacts; nothing was applied, so retry once.
- Imports never create sends, accounts or memberships.

Token management (`/api/organizations/{id}/api-tokens/`, session auth) accepts
`operations` on create; see [MMR sync API](../features/org-mmr-sync-api.md#token-operations).

## Org API connections

Guide: [Org API connections](../features/org-api-connections.md). Paths below are relative to
`/api/organizations/{id}/`, session auth with CSRF, org admins only.
Another org's connection IDs are `404`. Errors are `{"code", "detail"}` with a fixed
code; `409` for `configuration_changed` and other conflicts.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `api-connections/` | List connections (redacted: no key, hash or credential; `credential_present` instead). |
| POST | `api-connections/` | Create a connection. Everything is off and no key is issued. `201` with the row. |
| GET, PATCH | `api-connections/{cid}/` | Read or edit. PATCH needs `config_version`; a stale one is `409 configuration_changed`. `outbound_credential` (string) replaces the credential, `clear_outbound_credential: true` clears it; omit both to keep it. Changing the origin with a stored credential needs one of them (`credential_required_for_new_origin`). |
| DELETE | `api-connections/{cid}/` | Archive: turn everything off, revoke the key, clear the credential, cancel queued runs. History stays. |
| POST | `api-connections/{cid}/issue-key/`, `api-connections/{cid}/rotate-key/` | Body `{}` or `{"confirmed_operations": [...]}`. `201 {"connection", "credential": {"id", "prefix", "token"}}` with `Cache-Control: no-store`; the token is shown only here. `409 grant_confirmation_required` (with `operations`) when legacy keys would be consolidated. |
| POST | `api-connections/{cid}/revoke-key/` | Revoke the inbound key; outbound directions are unaffected. |
| POST | `api-connections/{cid}/test/` | Body `{"direction": "mmr_pull" \| "mmr_push" \| "promotion_push"}`. `202 {"run_id", "state"}`. Works on saved disabled connections; never writes domain data. |
| POST | `api-connections/{cid}/pull/` | Body `{}`. Queue a pull with the saved configuration; returns the active run if one exists. `202` with the run. |
| GET | `api-connections/{cid}/runs/?cursor=`, `api-connections/{cid}/runs/{run_id}/` | Run history (50 per page, opaque cursor) and one run's counters and redacted issues. |
| GET | `api-connections/{cid}/deliveries/?state=pending\|retry\|paused&cursor=` | Unsent MMR deliveries (50 per page) and `reasons.paused` totals over all paused deliveries. |
| POST | `api-connections/{cid}/deliveries/resume/` | Body `{"config_version"}`. Retry up to 500 paused deliveries whose reason is fixed under the current configuration. |
| POST | `api-connections/{cid}/deliveries/resync/` | Body `{"config_version", "confirm": true}`. Cancel unsent deliveries and queue the current value of every member at new revisions. |
| GET | `api-connections/promotion/` | The org's promotion stream: deployment-managed or adopted, and its bindings. |
| PUT | `api-connections/{cid}/promotion-binding/` | Body `{"events": [{"event_id", "occasion_id"}]}`. Edit the adopted stream's event bindings. |
| GET | `api-connections/{cid}/promotion/outbox/` | Promotion receipt counts by state and reason. |
| POST | `api-connections/{cid}/promotion/resume/`, `api-connections/{cid}/promotion/send-backlog/` | Resume paused receipts; release `backlog_held` receipts (body `{"confirmed_count"}` matching the current count). |

Create, edit, enable, issue and rotate share a budget of 30 per minute per org and per
admin; pull and test 5 per minute, and tests 100 per day per org. Reads, revoke,
archive and disable-only PATCHes are not limited.

### Internal org API sync routes

Used by the light Celery worker; `X-Internal-Token` and an allowed source IP. Responses
carry only IDs, lease tokens, states and fixed codes.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/internal/org-api-sync/claim/` | Body `{"limit": 1-50}`. Queue due scheduled pulls and lease due runs and deliveries: `{"claims": [{"kind", "id", "fence"}], "promotion_due"}`. |
| POST | `/api/internal/org-api-sync/runs/{run_id}/step/` | Body `{"fence"}`. One bounded step; returns `state`, `continuation`, `error_code` and the next `fence`. |
| POST | `/api/internal/org-api-sync/deliveries/{delivery_id}/step/` | Body `{"fence"}`. One MMR push attempt. |
| POST | `/api/internal/org-api-sync/promotion/step/` | Send one due promotion receipt for adopted orgs. |
| POST | `/api/internal/org-api-sync/cleanup/` | Purge runs past 90 days. |

Steps answer `429 busy` when the backend process already runs 4 steps.

## Response Format

All responses follow this format:

```json
{
  "id": 1,
  "field": "value",
  "created_at": "2024-01-01T00:00:00Z",
  "updated_at": "2024-01-01T00:00:00Z"
}
```

## Error Responses

```json
{
  "detail": "Error message"
}
```

| Status | Description |
|--------|-------------|
| 400 | Bad Request |
| 401 | Unauthorized |
| 403 | Forbidden |
| 404 | Not Found |
| 500 | Server Error |

## Organization standing

Generic reads over every standing track (`contribution`, `conduct`, `leadership`). Guide:
[Org Standing](../development/org-standing.md#generic-endpoints).

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| GET | `/api/organizations/{id}/standing/tracks/` | `{tracks: [{key, label, metrics: [{key, label, format, periodic, default}], can_view_rows, can_view_own, board_open, can_manage, can_moderate}]}`, one entry per unlocked track in registry order | Anyone |
| GET | `/api/organizations/{id}/standing/{track}/leaderboard/?metric=&period=` | `{track, metric, period, total, rows: [{member, value, sample, status}], rows_visible, own_row}`. `metric` defaults to the track's default; `period` is `all` or `YYYY-MM` for periodic metrics, and non-periodic metrics return `period: "current"`. `rows` holds at most 100 rows. `own_row` is the viewer's own row for every track, shown even when `rows` is hidden; `rows` and `own_row` are blanked by the track's access rule; `total` is `null` for conduct, and conduct rows with `status: "new"` have `value: null` (the viewer's own row keeps its value) | Per track (below) |

| Track | Metrics | Rows | Own row |
|-------|---------|------|---------|
| `contribution` | `points` (default), `entries`; periodic | Viewers who pass `can_view_org_members` | Signed-in members with entries in the period (`value` is points or entries by metric, `sample` the entry count); `null` otherwise |
| `conduct` | `show_rate`; not periodic; `status` is `ranked` or `new` | Ranking public or org staff, and `can_view_org_members` | Org members |
| `leadership` | `rating` (default, overall, 1-5), one `rating.<trait_key>` per active trait (not periodic), `points` (periodic); `sample` is the released review count for ratings and the entry count for points | Org staff, or `leaderboard_public` and `can_view_org_members`; rating boards list only `ranked` captains | Org members (an unrated member gets `value: null`, `status: "new"`) |

Unknown track is `404`; unknown metric or period is `400`; a locked feature is
`feature_locked`. With the conduct ranking private, an anonymous viewer gets `401`, a
non-member `not_permitted`, and a member `200` with `rows_visible: false`, `rows: []`
and their `own_row`.


## Internal Discord Role Sync

These backend-only endpoints use `X-Internal-Token` and the internal-service IP
allowlist. They are mounted at `/api/internal/discord/server-management/`.
They are not public organization-settings APIs.

| Method | Relative path | Purpose |
|---|---|---|
| GET | `orgs/` | List enabled, freshly verified organizations, organizations still revoking, and open role revocations. |
| POST | `orgs/{org_id}/lease/` | Acquire the organization's sync lease; 409 means another worker holds it. |
| DELETE | `orgs/{org_id}/lease/{lease_id}/` | Release the matching lease. |
| GET | `orgs/{org_id}/generation/` | Read the current sync generation and management state. |
| GET | `orgs/{org_id}/plan/` | Fetch the desired role roster and authorized category overwrites; unavailable plans explicitly return `available=false`. |
| POST | `orgs/{org_id}/sync-result/` | Store a validated result under the matching lease; report whether a newer generation requires requeue. |
| DELETE | `orgs/{org_id}/pending/` | Clear the roster-change debounce marker before processing. |
| GET | `revocations/{id}/` | Fetch a durable old-guild role revocation plan. |
| POST | `revocations/{id}/lease/` | Acquire the original organization lease, even after org deletion; only revocations without an org ID use a guild/role lease. |
| DELETE | `revocations/{id}/lease/{lease_id}/` | Release the matching revocation lease. |
| POST | `revocations/{id}/result/` | Record the result; `done` requires a fresh zero-holder count. |
| GET | `channels/plan/?scope=&id=&category_id=` | Team channel plan for one scope, limited to records of the org's current management and guild. |
| POST | `channels/record/` | Apply record state updates from a worker (at most 200). |
| POST / DELETE | `channels/{scope}/{id}/lease/[{lease_id}/]` | Acquire or release the scope org's sync lease for channel work. |
| POST | `channels/write-fence/` | Check, immediately before one Discord write, that the worker still owns the org lease and the job epoch still matches enabled management, guild, generation and active categories. |
| GET | `channels/due-cleanup/` | Lease and list records due for cleanup with members, managed, excluded and approved private IDs. |
| DELETE | `channels/due-cleanup/{lease_id}/` | Release cleanup scope and org leases. |
| GET / POST | `occupancy/` | Bot reports or workers read voice occupancy for recorded channels (5 min TTL). |
| POST | `jobs/{job_id}/` | Worker job progress; a terminal state records `OrgLog` counts. |

Plans and result bodies are defined in
`discordbot/server_management/internal_schemas.py`. Stale result leases return
409; malformed result bodies return 400. User accounts receive roles only when
active and their current Discord ID matches a Discord OAuth account link.
Organization owner and admins receive the admin role; staff receive the staff
role only when not also admins. Unlinked, unverified and absent users are
reported rather than assigned roles.

A revocation waits while a sync for the same org holds its lease, so deleting an
org cannot let revocation finish while an older sync is still writing. Bot-missing
revocations stay retryable: beat retries them after 30 minutes, then backs off
exponentially to a 12-hour cap. Any later non-missing result clears the backoff.

The 30-minute beat task fans out sync and revocation work. Roster changes enqueue
a debounced sync after commit; generation checks stop stale writes between batches.
Workers use HTTP plans/results and the Discord REST adapter, not database access.
Test-mode task wrappers perform no Discord writes.
