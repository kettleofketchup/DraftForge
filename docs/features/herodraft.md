# Hero Draft (Captain's Mode)

The Hero Draft system implements Dota 2's Captain's Mode for tournament matches, allowing team captains to ban and pick heroes in real-time via WebSocket. The same engine runs Deadlock drafts with tournament-sourced orders and hero portraits hotlinked from the community deadlock-api.com asset host; see [Game support and preset rollout](#game-support-and-preset-rollout).

| Captain 1 Perspective | Captain 2 Perspective |
|-----------------------|-----------------------|
| ![Captain 1](https://assets.kettle.sh/draftforge/gifs/captain1_herodraft.gif) | ![Captain 2](https://assets.kettle.sh/draftforge/gifs/captain2_herodraft.gif) |
| [:material-play-circle: Full Video](https://assets.kettle.sh/draftforge/videos/captain1_herodraft.webm) | [:material-play-circle: Full Video](https://assets.kettle.sh/draftforge/videos/captain2_herodraft.webm) |

![Team chat: both captains side by side](https://assets.kettle.sh/draftforge/gifs/herodraft_chat.webp)

Team chat, side by side: a member of each team right-clicks a hero to suggest a ban or pick and adds a line of team chat; each captain answers their own team, and neither sees the other team's messages. Earlier in the same draft both captains press <kbd>Enter</kbd> to open chat and trade `/all` lines; the full videos keep both teams talking through every phase. See [Chat](#chat).

![Pick phase: a captain picks a teammate's suggestion](https://assets.kettle.sh/draftforge/gifs/herodraft_chat_picks.webp)

## Overview

Hero Draft runs through several phases:

1. **Waiting** - Captains connect and ready up
2. **Rolling** - Coin flip to determine who chooses first
3. **Choosing** - Winner picks first pick OR side, loser gets remaining choice
4. **Drafting** - Bans and picks with timers in the preset's order (24 actions for Dota Captain's Mode, 16 or 18 for the Deadlock presets)
5. **Completed** - Draft finished, results saved

## Pinned lineups

When the game's [lineup is locked](bracket.md#game-lineups), the hero draft shows the
locked teams: the top bar and history use the recorded team names, captains and members,
even after a substitution or captain change. A pending game with no lock shows the live
teams.

The pinned view changes only what is displayed. Turns, ready-up, heartbeats, chat and
other permissions keep using the draft's live team, not the recorded lineup.

Each `draft_teams` entry in the API carries both views. `captain` and `members` are
live; `team_state_id`, `team_name`, `pinned_captain_id`, `pinned_member_ids` and
`pinned_members` describe the locked lineup and are `null` (or the live name) when the
game has no readable lock. The draft also returns the game's `lineup` summary (see
[Game lineup endpoints](../api/endpoints.md#game-lineups)).

A lineup correction never restarts a hero draft that is under way; it is refused until
the draft finishes or is reset.

## Data Models

### HeroDraft

| Field | Type | Description |
|-------|------|-------------|
| `game` | OneToOneField | Associated tournament game |
| `state` | CharField | Current phase (see HeroDraftState) |
| `roll_winner` | ForeignKey | Team that won the coin flip |
| `paused_at` | DateTimeField | Timestamp when draft was paused (null if not paused) |
| `created_at` | DateTimeField | Creation timestamp |
| `updated_at` | DateTimeField | Last update timestamp |

### HeroDraftState

| State | Description |
|-------|-------------|
| `waiting_for_captains` | Waiting for both captains to connect and ready |
| `rolling` | Coin flip phase |
| `choosing` | Winner/loser making pick order and side choices |
| `drafting` | Active ban/pick phase with timers |
| `paused` | Draft paused (captain disconnect or manual via captain/staff). Server stops broadcasting ticks. |
| `resuming` | 3-second countdown between PAUSED → DRAFTING. `resuming_until` carries the target timestamp. |
| `completed` | Draft finished successfully |
| `abandoned` | Draft cancelled |

### DraftTeam

| Field | Type | Description |
|-------|------|-------------|
| `draft` | ForeignKey | Parent HeroDraft |
| `tournament_team` | ForeignKey | Associated tournament team |
| `is_first_pick` | Boolean | Whether team has first pick |
| `is_radiant` | Boolean | Whether team is Radiant side |
| `reserve_time_remaining` | Integer | Reserve time in milliseconds (default 90000) |
| `is_ready` | Boolean | Whether captain has readied up |
| `is_connected` | Boolean | Whether captain is currently connected |

### HeroDraftRound

| Field | Type | Description |
|-------|------|-------------|
| `draft` | ForeignKey | Parent HeroDraft |
| `draft_team` | ForeignKey | Team making this pick/ban |
| `round_number` | Integer | Sequential round number (1-24) |
| `action_type` | CharField | `ban` or `pick` |
| `hero_id` | Integer | Selected hero ID (null until chosen) |
| `state` | CharField | `planned`, `active`, or `completed` |
| `grace_time_ms` | Integer | Grace time for this round (default 30000) |
| `started_at` | DateTimeField | When round became active |
| `completed_at` | DateTimeField | When round was completed |

## WebSocket Architecture

### Connection

Clients connect via WebSocket to `/api/herodraft/<draft_id>/`. The `HeroDraftConsumer` handles:

- Connection tracking (captain vs spectator)
- Initial state delivery
- Event broadcasting
- Pause/resume logic

### Events (Server → Client)

| Event Type | Description | Payload |
|------------|-------------|---------|
| `initial_state` | Full draft state on connect | `{draft_state: {...}}` |
| `captain_connected` | Captain joined | `{draft_team: {...}}` |
| `captain_disconnected` | Captain left | `{draft_team: {...}}` |
| `captain_ready` | Captain readied up | `{draft_team: {...}}` |
| `draft_paused` | Draft paused (captain disconnect) | `{metadata: {reason: "captain_disconnected"}}` |
| `resume_countdown` | Countdown before resume | `{metadata: {countdown_seconds: 3}}` |
| `draft_resumed` | Draft resumed | `{}` |
| `roll_triggered` | Coin flip started | `{}` |
| `roll_result` | Coin flip result | `{draft_team: {...}}` |
| `choice_made` | Pick order/side chosen | `{draft_team: {...}}` |
| `round_started` | New round began | `{draft_state: {...}}` |
| `hero_selected` | Hero picked/banned | `{draft_state: {...}}` |
| `draft_completed` | Draft finished | `{draft_state: {...}}` |
| `chat_history` | Chat messages this viewer may see, sent right after `initial_state` and again on resync | `{viewer: {...}, messages: [ChatMessage]}` |
| `chat_message` | One live chat message (team or all) | `{message: ChatMessage}` |
| `chat_ack` | Sender only: the server stored a message | `{client_msg_id?, id}` |
| `chat_error` | A chat send was refused, or chat failed on the server for this socket | `{code, client_msg_id?, viewer?}` |

### Messages (Client → Server)

Besides the existing draft actions, the client sends two chat messages. See [Chat](#chat) for the rules.

| Message Type | Payload |
|--------------|---------|
| `chat_send` | `{body: "<raw composer text>", client_msg_id?}` |
| `chat_suggest` | `{kind, hero_id, client_msg_id?}`, where `kind` is `suggest_pick` or `suggest_ban` |
| `chat_unsuggest` | `{kind, hero_id, client_msg_id?}`: withdraws the sender's own live suggestion of that `kind`; stored and delivered as an `unsuggest_pick` / `unsuggest_ban` team message |

### Tick Updates

During `drafting` and `resuming` phases, the server broadcasts `herodraft_tick` at 1Hz. Ticks carry **anchors** (server timestamps + durations), not pre-computed remainders — the client derives the countdown locally via `requestAnimationFrame` so the displayed timer stays smooth even when ticks are delayed, batched, or dropped.

**DRAFTING tick:**

```json
{
  "type": "herodraft_tick",
  "draft_state": "drafting",
  "server_time": "2026-05-21T18:42:13.421Z",
  "current_round": 0,
  "active_team_id": 123,
  "round_started_at": "2026-05-21T18:42:08.000Z",
  "round_grace_time_ms": 30000,
  "team_a_id": 123,
  "team_a_reserve_ms": 90000,
  "team_b_id": 456,
  "team_b_reserve_ms": 85000
}
```

**RESUMING tick** (during the 3s countdown after pause):

```json
{
  "type": "herodraft_tick",
  "draft_state": "resuming",
  "server_time": "2026-05-21T18:43:11.005Z",
  "resuming_until": "2026-05-21T18:43:14.000Z"
}
```

`team_a_reserve_ms` / `team_b_reserve_ms` are the team's **cumulative reserve at round start** (stable for the duration of the round). The active team's display value is computed client-side as `max(0, reserve - max(0, elapsed - grace))`. The server debits actual usage at pick-submit time, so the *next* round's tick carries the lower value forward.

### Client-Side Countdown

The store captures `serverClockOffsetMs = server_time - Date.now()` once on every tick receive. `useDraftCountdown` runs a `requestAnimationFrame` loop and recomputes the display values each frame against `Date.now() + serverClockOffsetMs` and the current tick's anchors. This decouples timer smoothness from broadcast cadence — even a 5-second tick gap doesn't freeze the UI.

**While paused, the server stops broadcasting ticks**, so the cached tick keeps reading `drafting` with a stale `round_started_at`. The hook reads the live `draft.state` from the store and skips its `setState` call while paused, freezing the displayed values until the next tick arrives (during RESUMING).

**Outbound timestamps** use `getServerNowISO()` (also derived from the offset). `submitPick` sends `client_picked_at` so the server can credit reserve against the picker's local clock rather than the server-receive time. The server applies a 2-second sanity window: stamps older than 2s or in the future fall back to server-receive.

### Shared tick runner

`draft/tasks/draft_tick.py` owns the Redis-locked 1 Hz loop, the prefix-keyed Redis keys (`<prefix>:connections:<id>`, `<prefix>:tick_lock:<id>`, `<prefix>:<id>:captain:<uid>:heartbeat`) and a per-prefix in-process registry. `draft/tasks/hero_tick.py` binds it to `"herodraft"` through `HeroDraftTickDriver`, so span names stay `herodraft.tick.*` and payloads are unchanged. `draft/tasks/team_tick.py` binds the same runner to `"teamdraft"` for the team draft.

`BaseDraftConsumer` splits `get_room_group_prefix()` (channel group) from `get_redis_prefix()` (Redis keys). The team draft (`DraftConsumer`) uses prefix `teamdraft` and shares the same base. The frontend countdown math lives in `~/lib/draftClock` (`captureClockOffset`, `remaining`, `useAnimationFrameClock`, `startHeartbeatLoop`).

Kick (`captain_kicked`, `captain_kick_failed`), connection-count (`connection_count_incremented`, `connection_count_decremented`) and broadcaster-shutdown (`tick_broadcasters_shutdown`) log events now carry `system=websocket`, so they no longer appear in `system=herodraft` dashboard panels.

## Pause/Resume System

### Trigger Conditions

The draft **pauses immediately** when:
- Any captain's heartbeat goes stale (>9s without keepalive) during `drafting`
- A captain or tournament staff member POSTs to `/api/herodraft/<pk>/pause/` (manual pause; sets `is_manual_pause=true`)

The draft **resumes** when:
- POST to `/api/herodraft/<pk>/resume/` by a captain or tournament staff
- Server transitions PAUSED → RESUMING with a 3-second countdown anchor (`resuming_until`)
- After 3s the tick loop transitions RESUMING → DRAFTING

### Backend Logic

**On Pause (heartbeat-stale or manual):**

1. Set `draft.state = PAUSED`
2. Store `draft.paused_at = now()`
3. Broadcast `draft_paused` event to all clients
4. Tick broadcaster stops on next iteration (`should_continue_ticking` returns False)

**On Resume (manual):**

1. Calculate `pause_duration = now() - draft.paused_at`
2. Adjust active round's `started_at` forward by `pause_duration + 3 seconds` and `save(update_fields=["started_at"])`
3. Set `draft.state = RESUMING`, `resuming_until = now() + 3s`, clear `paused_at` and `is_manual_pause`
4. Restart tick broadcaster — first ticks carry the RESUMING anchor; clients display "Resuming in N…"
5. After `resuming_until` passes, the tick loop's `check_resume_countdown` flips the draft to `DRAFTING` and broadcasts `draft_resumed`. Subsequent ticks carry the new `round_started_at`

**Timer Adjustment:**

The key insight is that elapsed time is calculated as:
```python
elapsed_ms = (now - round.started_at).total_seconds() * 1000
```

By pushing `started_at` forward by the pause duration + countdown, the elapsed time calculation automatically excludes the pause period.

### Edge Case: Disconnect During Countdown

If a captain disconnects during the "Resuming in 3...2...1..." countdown:
- Backend is already in DRAFTING state
- Disconnect triggers pause logic again
- Frontend receives `draft_paused`, cancels countdown, shows pause overlay

### Timing Tolerances

For responsive UX:
- Pause overlay should appear within 100ms of disconnect
- Resume countdown should start within 100ms of all captains connected
- Timer should resume exactly where it paused (no drift)

## Observability

Telemetry plumbing is shared across the whole backend (see [dev/telemetry/](../dev/telemetry/index.md)). This section documents what herodraft-specific signals you can expect and how to query them.

### Spans (Tempo)

Every WS-lifecycle span carries `ws.conn_id` (plus `ws.draft_id` and `user.id` when known) so Tempo correlation can stitch a session together with `{ .ws.conn_id = "abc..." }`.

| Span | Emitted by | Useful attributes |
|------|-----------|-------------------|
| `ws.connect`, `ws.disconnect`, `ws.heartbeat`, `ws.message` | `draft/consumers/base.py` | `ws.conn_id`, `ws.draft_id`, `user.id`, `ws.consumer` |
| `ws.captain_register`, `ws.captain_unregister` | `draft/consumers/base.py` | same base attrs; unregister also tags `ws.captain_unregistered` (bool) and `ws.skipped_reason` |
| `herodraft.submit_pick` | `draft/services/hero.py` | `ws.draft_id`, `draft.team_id`, `draft.hero_id`, `draft.client_picked_at`, `draft.round_number`, `draft.action_type`, `draft.elapsed_ms`, `draft.grace_used_ms`, `draft.reserve_used_ms`, `draft.reserve_before_ms`, `draft.reserve_after_ms`, `draft.pick_time_source` (`client` or `server_now`), `draft.pick_time_age_ms`, `draft.next_round_number`, `draft.completed` |
| `herodraft.tick.iteration` | `draft/tasks/draft_tick.py` (loop) / `draft/tasks/hero_tick.py` (driver) | `ws.draft_id`, `tick.iteration`, `tick.duration_s`, `tick.outcome`, `tick.stop_reason` |
| `herodraft.tick.<step>` | `draft/tasks/draft_tick.py` (loop) / `draft/tasks/hero_tick.py` (driver) | child of `tick.iteration`. Steps: `resume_countdown`, `captain_heartbeats`, `broadcast_tick`, `check_timeout`, `extend_lock`. Each carries `tick.step_duration_s` |

`herodraft.submit_pick` runs inside the parent `ws.message` span, so a single trace shows: client message arrives → handler dispatches → pick logic → DB commit → broadcast. Look for the trace by `ws.draft_id` or via the `traceID` derived field on any associated log line.

**Sample TraceQL (Tempo Explore):**

```traceql
# Every pick in a draft
{ name = "herodraft.submit_pick" && .ws.draft_id = 123 }

# Slow tick iterations
{ name = "herodraft.tick.iteration" && duration > 1500ms }

# Picks where the server fell back from client_picked_at
{ name = "herodraft.submit_pick" && .draft.pick_time_source = "server_now" }

# Picks that ran into reserve time (grace_used_ms == grace_time_ms means the team burned reserve)
{ name = "herodraft.submit_pick" && .draft.reserve_used_ms > 0 }
```

### Log events (Loki)

All logs carry `system="herodraft"` plus a `subsystem` discriminator. Filter by `service_name="backend"` for the relevant stream.

| `subsystem` | Event | Level | Trigger |
|-------------|-------|-------|---------|
| `state` | `draft_paused` | info | Manual pause (captain/staff POST to `/pause/`) |
| `state` | `draft_resumed` | info | Manual resume; includes `pause_duration_s`, `round_started_at_adjustment_s` |
| `state` | `draft_completed` | info | Final pick committed and draft state flipped to COMPLETED |
| `round` | `round_started` | info | A new round transitioned to `state="active"` (carries `round_number`, `action_type`) |
| `timing` | `round_started_at_adjusted` | info | Round anchor pushed forward by pause duration + 3s countdown |
| `heartbeat` | `heartbeat_missing` | warning | No heartbeat key in Redis for a connected captain |
| `heartbeat` | `heartbeat_stale` | warning | Heartbeat older than 9s |
| `heartbeat` | `heartbeat_triggered_pause` | info | Heartbeat-stale forced a state → PAUSED transition |
| `timer` | `tick_loop_started` / `tick_loop_stopping` / `tick_loop_ended` | info | Broadcaster lifecycle. `tick_loop_stopping.reason` is `no_connections`, `draft_state_paused`, `draft_state_completed`, etc. |
| `timer` | `tick_loop_healthy` | info | Heartbeat log every 30 ticks with `duration_s` |
| `timer` | `tick_loop_stalled` | error | Gap between consecutive ticks >1.5s (event loop blocked) |
| `timer` | `tick_skipped` | info / warning | `reason` ∈ {`wrong_state`, `no_active_round`, `not_found`} |
| `timer` | `tick_step_slow` / `tick_slow` | warning | Sub-step >300ms or whole iteration >1.5s |
| `timer` | `timeout_auto_pick` / `timeout_auto_pick_broadcast` | info | Auto-random fired (over grace + reserve) |
| `pick` | `pick_submitted` | info | Includes `elapsed_ms`, `grace_used_ms`, `reserve_used_ms`, `reserve_before_ms`, `reserve_after_ms`, `pick_time_source`, `pick_time_age_ms` |
| `pick` | `pick_time_too_old` / `pick_time_in_future` / `pick_time_naive_datetime` | warning | Server rejected `client_picked_at` and fell back to receive-time |
| `pick` | `pick_reserve_exhausted` | warning | Active team finished pick with reserve_time_remaining ≤ 0 |
| `pick` | `pick_elapsed_negative` | error | `now - round_started_at` < 0 (clock skew or DB clock drift) |

**Sample LogQL queries:**

```logql
# Full lifecycle of a specific draft
{service_name="backend"} | json | draft_id="123"

# Every pause/resume event across the cluster, with timing
{service_name="backend"} | json | event_name=~"draft_paused|draft_resumed|round_started_at_adjusted"

# Tick health for a draft (cadence, slow steps, stalls)
{service_name="backend"} | json | system="herodraft" | subsystem="timer" | draft_id="123"

# Captains whose heartbeat went stale (potential disconnect leading to pause)
{service_name="backend"} | json | event_name=~"heartbeat_(stale|missing|triggered_pause)"

# Picks that crossed grace and burned reserve, sorted by burn amount
{service_name="backend"} | json | event_name="pick_submitted" | reserve_used_ms > 0
```

### Derived fields → one-click navigation

The Loki datasource is configured (see [`docs/dev/telemetry/datasources/grafanacloud-logs.json`](../dev/telemetry/datasources/grafanacloud-logs.json)) so the following IDs in any log line become clickable:

| Field | Click action |
|-------|--------------|
| `trace_id` (any spelling: `traceID`, `trace_id`, body or label) | Open the trace in Tempo |
| `ws_conn_id` | Internal Loki query showing every event for that WebSocket from connect → disconnect |
| `user_id` | Internal Loki query for all events involving that user |
| `draft_id` | Internal Loki query for the entire herodraft session |

When debugging a pause complaint, the typical loop is: open Loki → filter by `draft_id` → find the `draft_paused` event → click its `trace_id` → see the `ws.message` → `herodraft.submit_pick` (or pause-endpoint) span in Tempo.

## Chat

The bottom toolbar of the draft modal has a chat composer with a message panel above it. Chat runs over the same draft WebSocket (`/api/herodraft/<id>/`); there is no separate chat endpoint and REST responses never include chat.

### Channels

Each draft has three channels:

- **Team chat**, one per team. Only the captain and members of that team can read or post.
- **All chat**, one per draft. Everyone viewing the draft can read it, spectators and logged-out viewers included. Only players on either team can post.

A team member's messages go to their team chat by default. To post to all chat, start the message with `/all ` (case-insensitive); the prefix is removed before the message is stored. A badge next to the input shows `TEAM` or `ALL` while you type, and every message in the log carries a `[TEAM]` or `[ALL]` badge.

The server decides where a message goes from the raw text. The client only previews the routing, so a client cannot post to all chat without the `/all` prefix, or into another team's chat.

### Hero suggestions

During the ban/pick phase (`drafting`), a team member can right-click a hero in the grid and choose **Suggest pick** or **Suggest ban**. The suggestion is posted to their team chat only and shows the hero's icon and name. Heroes that are already picked or banned cannot be suggested; the menu items are disabled and the server refuses them. Clicking a suggestion in the log selects that hero in the grid; for the captain on turn it also opens the pick/ban confirm dialog, provided the hero is still available.

Live suggestions also show on the grid itself, to the suggesting team only:

- Each hero with pick suggestions carries a small stack of the suggesters' avatars, ringed green, at its top-left. Ban suggestions show at the bottom-right, ringed red, and only during a ban round. Up to three avatars show; the rest collapse into a `+N` chip. Hovering the hero lists every suggester.
- On your team's turn, heroes suggested for the current action (picks on a pick round, bans on a ban round) get a bright green or red ring. Heroes with only the other kind of suggestion are not emphasised.
- Right-clicking a hero you suggested shows **Remove pick suggestion** / **Remove ban suggestion** in place of the suggest item. Removing posts a muted "removed" line to team chat and clears your avatar from the hero. You can only remove your own suggestions.
- Suggestions on a hero that has been picked or banned disappear.

Spectators get the browser's normal right-click menu. Suggestions are not available while the draft is paused, because the pause overlay covers the grid.

### Panel and preview (md and up)

The chat panel opens from the toggle button or by focusing the composer; it never opens by itself. While it is open, the hero grid gets bottom padding equal to the panel's height, so every hero row can be scrolled up above the panel.

While the panel is closed, new live messages show in a preview strip above the composer:

- At most two lines, one per message, cut off with an ellipsis. A new line pushes out the oldest, and each line fades out after about 4.5 seconds (it disappears without fading when reduced motion is on).
- Consecutive messages from the same sender merge into one line showing the latest text and a `×N` count.
- The strip ignores the mouse, so heroes under it can still be clicked and right-clicked.
- A team member only sees previews from their own team: team chat, suggestions, and all-chat messages whose sender is on their team (read from the draft's rosters). All-chat messages from the other team still count towards unread but are not previewed. Spectators see a preview of all chat.
- Your own suggestions show in the preview as confirmation; your own text messages do not.
- History and resyncs never preview, and there is no preview while the panel is open or below md (the bottom sheet is used there).

### Who sees what

| Viewer | Own team chat | Other team's chat | All chat | Can post |
|--------|---------------|-------------------|----------|----------|
| Team captain or member | Read and post | Never | Read and post | Team, all, suggestions |
| Player on **both** rosters | None | Never | Read only | Nothing (ask an admin to fix the roster) |
| Spectator / logged out | n/a | Never | Read only | Nothing |
| Staff, org admin, superuser | Only if on a roster | Never | Read only | Same as their roster role |

Staff get no extra chat access through the app. Team chat can only be read by others through the Django admin.

Privacy is enforced on the server:

- Team messages are sent only to the WebSocket group of that team, and each delivery is checked again against the current roster before it is sent. A socket reuses a passed roster check for up to 5 seconds (its login session is still checked on every frame); any roster change resync or failed check clears it.
- History (the last 100 messages you may see) is filtered per user by a database query when you connect.
- A player only sees team messages posted after they joined the team. A player who is removed from a team stops receiving its chat straight away, and gets a fresh history without it.
- Logging in, logging out or switching account with the draft open reconnects the socket as the new user and starts chat from scratch: the log, unread count, panel state and any error from the previous user are dropped. Closing the draft does the same.
- Logging out with the draft open reconnects the socket as a spectator and clears the log.
- Team chat stays private after the draft ends.
- A forced team reset (re-initialising the tournament draft) deletes the team chat of the reset teams' drafts that are still in play. Completed and abandoned drafts keep their team chat; players the reset removed lose access to it, and anyone added to the team later only sees messages from after they joined.

### Limits

| Rule | Value |
|------|-------|
| Message length | 1-500 characters, after removing control characters and invisible format characters (bidi overrides, zero-width spaces; ZWJ and ZWNJ are kept) and trimming (the `/all ` prefix does not count) |
| Rate limit | Per user per draft, in two separate buckets: team chat (text and suggestions combined) 8 per 10 seconds, all chat 4 per 10 seconds |
| History on connect | Last 100 visible messages |
| Messages kept in the client | 200 |
| Text chat | Open in every state until the draft ends, including while paused |
| Suggestions | Only while `drafting` |
| Completed or abandoned draft | Read-only; history stays visible to the same people |

Messages are plain text. Newlines and Unicode line or paragraph separators become spaces, and markdown and links are not rendered.

### Error codes

`chat_error.code` is one of:

| Code | Meaning |
|------|---------|
| `not_participant` | Sender is not on either team (spectators are read-only) |
| `ambiguous_team` | Sender is on both rosters |
| `empty` / `too_long` | Body is empty or over 500 characters |
| `rate_limited` | Over 8 team messages, or 4 all-chat messages, in 10 seconds |
| `draft_closed` | Draft is completed or abandoned |
| `draft_inactive` | Suggestion sent outside `drafting` |
| `hero_unavailable` | Hero does not exist or is already picked or banned |
| `not_suggested` | `chat_unsuggest` for a suggestion the sender does not currently have live |
| `bad_request` | Malformed message |
| `unavailable` | Chat failed on the server (including the rate limiter being down); the draft socket stays open |

If `unavailable` arrives before chat history, chat failed to start for that socket: the composer shows "Chat unavailable" and is disabled until the socket reconnects. Any later send or suggestion clears the inline error, and the error has a dismiss button.

If a roster lookup fails later (for example the database is briefly locked), the server fails closed: it holds the socket as a spectator, delivers no team messages to it, and sends `unavailable` once with `viewer` set to the spectator role so the composer turns read-only. The next team message or send retries the lookup; when it succeeds the socket gets a fresh `chat_history` with its real role, which includes any team messages it missed.

### Chat message shape

```json
{
  "id": "6f0c2c9e-0d3a-4c51-9b7a-2f1e6b8d3c10",
  "channel": "team",
  "team_id": 12,
  "kind": "suggest_ban",
  "hero_id": 74,
  "body": "",
  "created_at": "2026-11-20T18:01:02.123456Z",
  "sender": {"pk": 3000, "username": "...", "nickname": "...", "avatarUrl": "...", "discordId": "..."}
}
```

`id` is a public UUID; the database id is never sent. `team_id` is the `Team` pk and is `null` for all chat. `chat_history.viewer` is `{role: "member" | "spectator" | "ambiguous", team_id, can_post_team, can_post_all}`.

### Data model

Chat is stored in `HeroDraftChatMessage` (draft, channel, team, sender, kind, hero_id, body, public_id). `HeroDraftChatMembership` records when each user joined and left a team for a draft, which limits what history they can see. Neither model is cached by cacheops. Both live in the `draft` app (`backend/draft/models/hero_chat.py`), and the rules live in `backend/draft/services/hero_chat.py`.

### Chat log events

All chat logs use `system="herodraft"`, `subsystem="chat"`. Message text and hero ids are never logged.

| Event | Level | Trigger |
|-------|-------|---------|
| `herodraft_chat_sent` | info | Message stored; carries `channel` and `length` |
| `herodraft_chat_publish_failed` | error | Message was stored but the channel layer refused it; the sender still gets the ack and their own copy, so they do not resend |
| `herodraft_chat_rejected` | info / error | Send refused; carries `code` (`rate_limited` included; error level for `unavailable`) |
| `herodraft_chat_rejections_throttled` | warning | A socket passed 8 refused frames in 10 s; its further `herodraft_chat_rejected` and `ws_malformed_message` logs are dropped until the window ends |
| `herodraft_chat_rate_limit_redis_unavailable` | warning | Redis failed; the send is refused. Carries the `channel` bucket |
| `herodraft_chat_delivery_revoked` | info | A team frame was dropped because the user is no longer on that team |
| `herodraft_chat_ambiguous_membership` | warning | User is on both rosters |
| `herodraft_chat_bootstrap_failed` | error | Chat history or a roster lookup failed; the socket stays open as a spectator until a later lookup succeeds |
| `herodraft_chat_resync_broadcast_failed` / `herodraft_chat_roster_failed` / `herodraft_chat_resync_roster_failed` | warning | Roster change could not be pushed to open sockets |
| `herodraft_chat_membership_open_race` | warning | Two connects opened the same membership row at once |

## API Endpoints

### Get Draft State

```
GET /api/herodraft/<draft_id>/
```

Returns full draft state including teams, rounds, current phase, the frozen
`draft_config` snapshot, `configuration_revision` and `configuration_error`
(see [draft snapshot](#draft-snapshot-revision-and-transport)).

### Supported Hero-Draft Options

```
GET /api/herodraft/options/?game_type=<1|2>
```

Lists reviewed executable presets, their catalogs and provenance, and any
blockers or coverage notices for one game
(see [supported-options endpoint](#supported-options-endpoint)).

### Submit Pick/Ban

```
POST /api/herodraft/<draft_id>/pick/
```

**Request:**
```json
{
  "hero_id": 1
}
```

### Ready Up

```
POST /api/herodraft/<draft_id>/ready/
```

### Flip Coin

```
POST /api/herodraft/<draft_id>/flip/
```

### Make Choice (Pick Order/Side)

```
POST /api/herodraft/<draft_id>/choose/
```

**Request:**
```json
{
  "choice": "first_pick"  // or "second_pick", "radiant", "dire"
}
```

## Frontend Implementation

### File Structure

```
frontend/app/
├── components/herodraft/
│   ├── HeroDraftModal.tsx      # Main modal container
│   ├── DraftTopBar.tsx         # Team info, avatars, timers
│   ├── HeroGrid.tsx            # Hero selection with search
│   ├── DraftPanel.tsx          # Draft timeline visualization
│   ├── HeroDraftHistoryModal.tsx # Event history display
│   ├── chat/                   # Chat panel, composer, log, suggest menu, pure reducer/parser
│   ├── hooks/
│   │   └── useHeroDraftWebSocket.ts  # WebSocket connection hook
│   ├── api.ts                  # HTTP API functions
│   ├── schemas.ts              # Zod runtime validation
│   └── types.ts                # TypeScript type definitions
├── store/
│   └── heroDraftStore.ts       # Zustand state store
└── pages/herodraft/
    └── HeroDraftPage.tsx       # Page component
```

### Key Components

| Component | Purpose |
|-----------|---------|
| `HeroDraftModal` | Main container for draft UI |
| `DraftTopBar` | Timer display, team info, turn indicator |
| `HeroGrid` | Hero selection grid with filtering |
| `DraftPanel` | Pick/ban slots display |

### WebSocket Hook (`useHeroDraftWebSocket`)

Manages WebSocket connection with automatic reconnection:

```typescript
interface UseHeroDraftWebSocketOptions {
  draftId: number | null;
  enabled?: boolean;  // Only connect when enabled
  onStateUpdate?: (draft: HeroDraft) => void;
  onTick?: (tick: HeroDraftTick) => void;
  onEvent?: (event: HeroDraftEvent) => void;
}

interface UseHeroDraftWebSocketReturn {
  isConnected: boolean;
  connectionError: string | null;
  reconnectAttempts: number;
  reconnect: () => void;
}
```

**Reconnection Strategy:**
- Base delay: 1000ms
- Max delay: 30,000ms (30s)
- Max attempts: 10
- Exponential backoff: 1s → 2s → 4s → 8s → 16s → 30s...

**Message Types Handled:**
- `initial_state` - Full state on connect/reconnect
- `herodraft_event` - Events with optional state update
- `herodraft_tick` - Timer updates every second

### State Management (Zustand)

```typescript
interface HeroDraftState {
  draft: HeroDraft | null;
  tick: HeroDraftTick | null;
  selectedHeroId: number | null;
  searchQuery: string;

  // Actions
  setDraft: (draft: HeroDraft) => void;
  setTick: (tick: HeroDraftTick) => void;
  setSelectedHeroId: (heroId: number | null) => void;
  setSearchQuery: (query: string) => void;
  reset: () => void;

  // Computed helpers
  getCurrentTeam: () => DraftTeam | null;
  getOtherTeam: () => DraftTeam | null;
  isMyTurn: (userId: number) => boolean;
  getUsedHeroIds: () => number[];
}
```

### Event Handling

Events are processed in `HeroDraftModal.handleEvent()`:

```typescript
switch (event.event_type) {
  case "captain_ready":
    toast.info(`${captainName} is ready`);
    break;
  case "captain_connected":
    toast.success(`${captainName} connected`);
    break;
  case "captain_disconnected":
    toast.warning(`${captainName} disconnected`);
    break;
  case "draft_paused":
    toast.warning("Draft paused - waiting for captain to reconnect");
    setResumeCountdown(null); // Cancel any active countdown
    break;
  case "resume_countdown":
    const seconds = event.metadata?.countdown_seconds ?? 3;
    setResumeCountdown(seconds);
    toast.info(`Resuming in ${seconds}...`);
    break;
  case "draft_resumed":
    toast.success("Draft resumed - all captains connected");
    setResumeCountdown(null);
    break;
  // ... more event types
}
```

### Pause Overlay Implementation

The pause overlay shows in two states:
1. **Waiting** - When `draft.state === "paused"` and no countdown
2. **Countdown** - When `resumeCountdown` is active

```tsx
{(draft.state === "paused" || resumeCountdown !== null) && (
  <div className="absolute inset-0 bg-black/70 flex items-center justify-center">
    {resumeCountdown !== null && resumeCountdown > 0 ? (
      // Countdown state - green text
      <>
        <h2 className="text-3xl font-bold text-green-400">
          Resuming in {resumeCountdown}...
        </h2>
        <p>All captains connected</p>
      </>
    ) : (
      // Waiting state - yellow text
      <>
        <h2 className="text-3xl font-bold text-yellow-400">
          Draft Paused
        </h2>
        <p>Waiting for captain to reconnect...</p>
        <Button onClick={reconnect}>Reconnect</Button>
      </>
    )}
  </div>
)}
```

**Countdown Timer Effect:**

```typescript
useEffect(() => {
  if (resumeCountdown === null || resumeCountdown <= 0) return;

  const timer = setTimeout(() => {
    setResumeCountdown((prev) =>
      prev !== null && prev > 0 ? prev - 1 : null
    );
  }, 1000);

  return () => clearTimeout(timer);
}, [resumeCountdown]);
```

### Pause Overlay Behavior

| Event | Action |
|-------|--------|
| `draft_paused` | Show overlay with "Waiting..." message, cancel any countdown |
| `resume_countdown` | Start countdown from received seconds (usually 3) |
| `draft_resumed` | Clear countdown, overlay hides when state changes to "drafting" |
| `draft_paused` during countdown | Cancel countdown, show waiting message |

### Test IDs

All components have `data-testid` attributes for Playwright testing:

| Test ID | Element |
|---------|---------|
| `herodraft-modal` | Main modal container |
| `herodraft-paused-overlay` | Pause/countdown overlay |
| `herodraft-paused-title` | "Draft Paused" heading |
| `herodraft-countdown-title` | "Resuming in X..." heading |
| `herodraft-reconnect-btn` | Reconnect button |
| `herodraft-reconnecting` | Connection status indicator |
| `herodraft-hero-{id}` | Hero buttons in grid |
| `herodraft-confirm-dialog` | Pick confirmation dialog |
| `herodraft-chat-input` | Chat composer input |
| `herodraft-chat-send` | Chat send button |
| `herodraft-chat-target` | `TEAM` / `ALL` badge for the message being typed |
| `herodraft-chat-error` | Inline chat error under the composer |
| `herodraft-chat-error-dismiss` | Dismiss button on the inline chat error |
| `herodraft-chat-panel` | Chat panel above the toolbar (md and up) |
| `herodraft-chat-preview` / `herodraft-chat-preview-line` | Closed-panel preview strip and its lines (md and up) |
| `herodraft-chat-preview-count` | `×N` count on a merged preview line |
| `herodraft-chat-sheet` | Chat bottom sheet (below md) |
| `herodraft-chat-log` | Message list |
| `herodraft-chat-message-{id}` | A chat message; has `data-channel`, `data-kind`, `data-hero-id` |
| `herodraft-chat-suggestion-{id}` | A hero suggestion row |
| `herodraft-chat-new-messages` | "New messages" jump button |
| `herodraft-chat-toggle` | Button that opens the chat panel or sheet |
| `herodraft-chat-unread` | Unread count on the toggle; your own messages never count. Kept across reconnects of the same user, and messages that arrived during the gap are added |
| `herodraft-hero-suggest-menu` | Right-click menu on a hero |
| `herodraft-hero-suggest-pick` / `herodraft-hero-suggest-ban` | Suggest pick / ban menu items |
| `herodraft-hero-unsuggest-pick` / `herodraft-hero-unsuggest-ban` | Remove pick / ban suggestion menu items |
| `herodraft-hero-{heroId}-pick-suggesters` / `-ban-suggesters` | Suggester avatar stack on a hero (`data-count` = total suggesters) |
| `herodraft-chat-withdrawal-{id}` | A "removed suggestion" row in the log |
| `hero-visual` | Wrapper around every hero image or name tile |
| `hero-name-tile` | Full-name tile shown when a hero has no image URL or its image fails to load |
| `hero-draft-preset-select` | Preset picker on event, series, org-default and tournament forms |
| `hero-draft-preset-status` | Status badge for the stored selection |
| `hero-draft-preset-details` | Provenance, sides and pool of the shown preset |
| `hero-draft-preset-notices` | Coverage notices under the picker |
| `hero-draft-preset-loading` / `-unavailable` / `-invalid` | Picker loading, no presets, and stored-selection error states |
| `hero-draft-preset-required` / `-team-size` | Auto-create and team-size hints |

## Game support and preset rollout

!!! info "Deadlock presets"

    Two Deadlock presets ship. `deadlock-16` is the order College Deadlock DCS
    Season 3 used in its group stage and the Asia Pacific Pro League used in
    Seasons 1 and 2; `deadlock-18` is the order DCS Season 3 used in its playoffs.
    Each preset is labelled with the events and editions that used it. They are
    not Valve-official, and no tournament organizer has endorsed them. Heroes are
    shown as text; no Deadlock art ships (see
    [release gates](#release-gates-and-coverage-notices)). The register covers
    only events that publish a quotable order; it is not a complete collection of
    top tournaments.

PR1 (#1148) supplied the shared rules/presentation/chat foundations. PR2 (#1174)
added versioned catalogs, presets, frozen snapshots, owner selections and a
fail-closed frontend gate, with no Deadlock presets behind four evidence gates.
PR3 closes the three release gates with committed evidence, enables the two
presets, renders Deadlock in the shared draft UI and adds the preset picker.
Missing evidence never permits a custom-order fallback. Custom ordering templates
remain future work; `sequence_source` stays `kind: "preset"`.

### Shared engine boundary

`backend/draft/rules/types.py` still defines frozen `DraftRules`: ordered
`hero_ids` and `sequence` of `(is_first_pick_team, pick|ban)` steps, independent
of stored side. `DOTA_RULES` remains the exact Dota v1 baseline used by tests and
the archived manifest. Rounds, timers, availability, timeout selection, chat and
suggestions reuse one execution path; there is no Deadlock-specific engine, store,
route or renderer. Frontend presentation remains catalog scoped
(`frontend/app/components/herodraft/presentation/`); integer hero IDs mean nothing
outside their accepted snapshot and must never be cached globally by numeric ID.

### Configuration owners and API-only selection

`hero_draft_config` is a nullable selection on organization event defaults,
repeaters, events and tournament `DraftOptions`. A new standalone event or
series that omits the field takes the organization default when both are for the
same game, validated like an explicit selection; an explicit value, including
`null`, wins. Repeaters copy/cascade it to their events; event synchronization
carries it into future tournaments. These settings never silently rewrite an existing draft. Hero-draft
presets remain separate from Dota-only lobby modes.

A concrete supported Dota selection, usable in an authorized owner PATCH body:

```json
{
  "hero_draft_config": {
    "schema_version": 1,
    "preset_key": "dota-captains",
    "preset_version": "1"
  }
}
```

Only references are accepted: no raw sequence, eligible-ID override, asset URL or
custom-template payload. Versions are strings. Unknown keys, malformed schema,
unsupported games, mismatched game/team size and unavailable presets are rejected.
A null Dota selection uses the current bundled Dota default for new drafts;
unconfigured legacy Dota retains its existing roster behavior. Deadlock has no
bundled default, so a Deadlock owner needs an explicit selection:

```json
{
  "hero_draft_config": {
    "schema_version": 1,
    "preset_key": "deadlock-16",
    "preset_version": "1"
  }
}
```

A null Deadlock selection saves while auto-create is off but cannot create a
draft. Turning auto-create on with a null Deadlock selection returns a field-level
400 on `hero_draft_config` with `deadlock_preset_required`. A Deadlock event with
five players per team cannot select a six-player preset
(`hero_draft_team_size_mismatch`).

Owner reads include read-only `hero_draft_config_status`:

```json
{
  "state": "unconfigured",
  "resolved_preset_version": null,
  "code": "deadlock_preset_required"
}
```

| State | Meaning |
|-------|---------|
| `unconfigured` | Null selection; Dota has no error code, Deadlock reports `deadlock_preset_required` |
| `current` | The selection resolves to the stored preset version |
| `superseded` | A reviewed successor resolves to a newer version; `resolved_preset_version` names it |
| `stale` | Retired selection has no usable successor (`hero_draft_preset_stale`) |
| `invalid` | Malformed, unknown, wrong-game/team-size or otherwise unavailable configuration; inspect `code` |

Stored owner selections are not rewritten when a successor appears. New creation
and explicit staff reset resolve reviewed successors; an explicit new selection of
a superseded version is rejected with `hero_draft_preset_superseded`. An event
created without `hero_draft_config` inherits the org default moved to its reviewed
successor, and the create form seeds that upgraded selection. Withdrawal
removes new-creation availability, not recognition of valid existing snapshots.

#### Supported-options endpoint

`GET /api/herodraft/options/?game_type=1` (Dota) or `game_type=2` (Deadlock) is public
and uses only shipped manifests, never a live upstream API. Supply exactly one
supported integer query value. Malformed/missing/repeated values return 400.
The Deadlock response, with the catalog's hero list and long text shortened:

```json
{
  "schema_version": 1,
  "game_type": 2,
  "availability": "supported",
  "blockers": [
    {"game_type": 2, "code": "deadlock_top_event_coverage_incomplete", "kind": "coverage", "detail": "Night Shift, 1win, Death Slam, R1 and Guildlock publish no quotable draft sequence; only College Deadlock S3 and APL S1/S2 are covered."},
    {"game_type": 2, "code": "deadlock_eligibility_not_organizer_approved", "kind": "coverage", "detail": "…"},
    {"game_type": 2, "code": "deadlock_source_unversioned", "kind": "coverage", "detail": "…"}
  ],
  "catalogs": [
    {
      "key": "deadlock",
      "version": "1",
      "game_type": 2,
      "digest": "e068be88c995ae03dc1d812401c091705b8aa8e661971efbf770a97aa11a6fee",
      "build": "6899 (SourceRevision 11312395, VersionDate Dec 06 2026)",
      "source_url": "https://github.com/SteamDatabase/GameTracking-Deadlock/blob/741383d8ab9953c63d42ebff59b51ea180805e1f/game/citadel/pak01_dir/scripts/heroes.vdata",
      "retrieved_at": "2026-12-10",
      "source_digest": "08f2549529135386935ab358b572c5abc0eca578e8d64e39bd8b6ec5317d6108",
      "eligibility_policy": "Released heroes (EHeroDevState_Release) at build 6899, excluding heroes flagged m_bInDevelopment (ids 86 and 88). …",
      "data_terms": "… DraftForge ships only the identifiers and names needed to label draft choices, and no art, audio or game files. No permission from Valve is asserted.",
      "asset_terms": "Hero portraits are hotlinked from the community deadlock-api.com asset host (https://assets-bucket.deadlock-api.com/assets-api-res/images/heroes/, …, retrieved 2026-12-11). The images are Valve game art. DraftForge hosts and vendors no art. The asset host publishes no terms. …",
      "catalog_verified": true,
      "eligibility_verified": true,
      "terms_verified": true,
      "heroes": [{"id": 1, "slug": "inferno", "name": "Infernus"}, {"id": 2, "slug": "gigawatt", "name": "Seven"}]
    }
  ],
  "presets": [
    {
      "key": "deadlock-16",
      "version": "1",
      "catalog_key": "deadlock",
      "catalog_version": "1",
      "sequence_digest": "128cc653a1470eb50b55069cdb3b36b0cef177464dae2ffe944fdeab497fdde3",
      "team_size": 6,
      "action_count": 16,
      "provenance": [{"id": "dcs-season-3-groups"}, {"id": "apl-season-1"}, {"id": "apl-season-2"}],
      "side_labels": ["Side A", "Side B"],
      "eligible_count": 42,
      "eligibility_mode": "current_pool"
    },
    {
      "key": "deadlock-18",
      "version": "1",
      "catalog_key": "deadlock",
      "catalog_version": "1",
      "sequence_digest": "6b6434ee4724a1238c369c812cc1b904cd1cb1edb42cf83fa8558fe961b6dea5",
      "team_size": 6,
      "action_count": 18,
      "provenance": [{"id": "dcs-season-3-playoffs"}],
      "side_labels": ["Side A", "Side B"],
      "eligible_count": 42,
      "eligibility_mode": "current_pool"
    }
  ],
  "current_default": null
}
```

Each blocker has a `kind`. A `release` blocker gates its game: while one is open,
`presets` is empty and `availability` is `"unavailable"`, and the registry refuses
to load if presets exist next to an open release blocker. A `coverage` blocker is
an advisory notice that the picker shows under the preset; it never hides presets.
Each preset reports `side_labels`, `eligible_count` and
`eligibility_mode: "current_pool"`: a historical order applied to today's pool,
not an exact reproduction of the pool the event played on. Provenance records
(full in the real response) carry source URL, section, retrieval date, extract
digest and limitations. Only executable reviewed selections appear in `presets`.
Public options cannot select the synthetic test registry.

#### Upgrade behavior for legacy Deadlock owners

Existing Deadlock events/repeaters/tournaments with auto-create on and null
selection are **not silently repaired or switched to Dota**. They stop receiving
new (previously Dota) hero drafts; their status and attempted creation report
`deadlock_preset_required`. The internal sweep omits those games and logs
`herodraft_sweep_skipped` with the configuration code.

Unrelated legacy edits remain possible when configuration values are unchanged.
Changing relevant values or enabling auto-create without a supported preset returns
a field-level 400 on `hero_draft_config`: `deadlock_preset_required` when no preset
is selected, `hero_draft_preset_unavailable` when the selected preset is not
enabled. Each cascade destination is validated separately:
a name-only owner PATCH can still be rejected if its implicit cascade would turn
on an unconfigured destination or otherwise change invalid configuration. Such
rejection is atomic; it does not partially save the owner or destinations.

### Draft snapshot, revision and transport

Every new draft freezes resolved rules in `draft_config`; the owner stores only a
selection. REST full state and WebSocket full state at `/api/herodraft/<id>/`
share the same serializer. `game` remains the match primary key, **not** a game-type
discriminator. There is no separate `/ws/` route.

| Snapshot field | Wire meaning |
|----------------|--------------|
| `schema_version` | Integer `1` |
| `game_type` | Integer `1` (Dota) or `2` (Deadlock) |
| `catalog_key`, `catalog_version`, `catalog_digest` | Immutable catalog identity/version and content fingerprint |
| `pool_digest`, `eligible_hero_ids` | Ordered authoritative eligible pool and fingerprint |
| `sequence_source` | `{ "kind": "preset", "key": "dota-captains", "version": "1" }`; only preset kind exists |
| `sequence_digest`, `sequence` | Fingerprint and expanded ordered `{ "team": "first"|"second", "action": "pick"|"ban" }` steps |
| `team_size` | Picks required per team (Dota 5; Deadlock 6) |
| `provenance_ids` | References into the bundled historical manifest archive |
| `side_labels` | Two display labels in stored-side order, independent of first/second pick (Dota `Radiant`/`Dire`, Deadlock `Side A`/`Side B`) |

Full state additionally contains integer `configuration_revision` (starts at 1)
and nullable `configuration_error`. Valid state has `configuration_error: null`.
An unreadable snapshot returns `draft_config: null` and
`configuration_error: { "code": "…", "detail": "…" }` with neutral detail rather
than raw untrusted configuration. Snapshots/revisions are server-owned, not client
write fields. Pydantic definitions live in `draft/catalogs/schemas.py`; generated
TypeScript/Zod bindings and the archived Dota allowlist must stay synchronized.

Eligible IDs are strict integers 1–32767, not booleans, floats or numeric strings;
pools contain 1–1024 distinct IDs, sequences 1–128 individual actions with enough
unique heroes and the exact per-team pick count. Selections are limited to 4 KiB /
depth 4 and snapshots to 256 KiB / depth 12. Snapshot recognition requires an exact
archived configuration, not merely a valid JSON shape. Unknown identities fail
closed; catalog numeric ID collisions never authorize Dota metadata lookup.

`get_draft_rules(draft)` reads the saved snapshot. The old global
`ALL_HERO_IDS` and `CAPTAINS_MODE_SEQUENCE` exports were removed. Public/internal
creation, direct model construction, timeout selection and suggestions share the
same catalog rules. Creation is atomic, requires assigned teams/captains and
checks tournament membership; an existing draft is returned without reconfiguration.
Locked pick submission rechecks captaincy, state, active-round/sequence agreement,
eligibility and availability before changing timing or rounds. JSON pick bodies
require numeric `hero_id`; clients cannot supply actor/system authorization fields.

| Error code | Recovery/meaning |
|------------|------------------|
| `deadlock_preset_required` | Owner has no Deadlock preset; no Dota fallback |
| `hero_draft_preset_unavailable` / `hero_draft_preset_stale` | Select an available reviewed preset when one exists |
| `hero_draft_preset_game_mismatch` / `hero_draft_team_size_mismatch` | Correct owner configuration |
| `catalog_change_requires_new_draft` | Conversion to another catalog lineage requires a new draft |
| `unknown_configuration` / `draft_configuration_missing` | Snapshot cannot be executed; investigate configuration |
| `hero_not_eligible` / `hero_unavailable` | Pick is outside the pool or already used |
| `not_draft_captain` | Fresh locked authorization failed (HTTP 403) |
| `round_configuration_mismatch` | Stored round disagrees with the snapshot; investigate/reset |

Creation/reset configuration failures use 400 `{code, detail}`; pick rejections
use `{error, code}` (403 for forbidden, otherwise 400). Suggestions keep neutral
`unavailable` for configuration failures, without exposing hero IDs. A typed
timeout defect rolls back its attempt and stops the tick loop; one defect is
logged per revision in Redis. Resetting to a valid newer revision permits ticking
again; there is no random Dota fallback.

### Historical baseline, reset and team-slot replacement

The migrations backfill **every historical draft** with the frozen Dota v1
compatibility baseline, including drafts under Deadlock tournaments. This records
the behavior they actually used, not a reconstruction of a historical tournament
pool. Dota v1 has 127 heroes and the existing 24-action Captain's Mode order.
Dota null-selection creation uses the current-default pointer; archived versions
remain recognized/renderable when later versions are added.

The current default is `dota-captains@2` on catalog `dota@2`: the v1 pool plus
Bex (ID 150, `dotaconstants` 10.10.0) with the same order. `dota-captains@1` is
retired with v2 as its successor, so owners pinned to v1 create v2 drafts while
existing v1 drafts keep their snapshot. A new hero follows the same path: append
`dota-vN.json` (its `source_digest` is the sha256 of the package's
`build/heroes.json`), add `dota-captains@N` and the successor link, move
`current_default`, bump `dotaconstants`, then run `just py::gen-herodraft-archive`.

An existing draft never auto-upgrades. In-place catalog lineage is
`(game_type, catalog_key)` with stable ID-to-canonical-slug meaning across versions.
An explicit staff reset may adopt newer same-lineage catalog/pool/order versions
and timers, then increments the revision once. Another lineage requires a **new
draft**, with `catalog_change_requires_new_draft` before destructive work. Missing,
withdrawn or invalid owner configuration also rejects before writes. A historical
Dota draft in an unconfigured Deadlock tournament therefore cannot staff-reset by
silently resolving Dota again.

Team-slot replacement is different: it keeps the **entire saved snapshot**,
re-snapshots timers, clears rounds/readiness and increments the revision once.
It does not resolve today's owner selection, so bracket advancement still works
for historical Dota snapshots under Deadlock parents. Both reset paths preserve
chat, suggestion/withdrawal history and audit events; continuing team membership
tenure is retained, departed membership closes and new membership opens.

Terminal exceptions are deliberate: clearing a required team slot deletes its
draft. Replacing a slot on a draft whose stored snapshot is corrupt deletes the
draft **and its chat by cascade**, logs `herodraft_invalidated_corrupt_snapshot`
and broadcasts `draft_invalidated` after commit. It does not block the bracket
write. This is terminal invalidation, not an in-place catalog conversion.

### Frontend compatibility boundary

The modal shell keeps transport, reconnect, safe navigation, Activity header and
recovery controls available. Only an explicit, validated snapshot that the shipped
archive recognizes may mount `HeroDraftContent`, its scoped presentation provider,
grid, chat, previews, history, completion, confirmations and hero-name toasts.
Missing, malformed or unknown configurations, and Deadlock snapshots whose catalog
or configuration is not in the shipped archive, render a neutral recoverable state.
The production shell has no presentation override; consumers without a provider
throw instead of defaulting to Dota. Internal tests inject presentation only below
this boundary.

The compatibility policy uses the generated per-game archive (`SHIPPED_ARCHIVE` in
`configuration/archive.generated.ts`: one entry per game type with its catalogs and
configurations, regenerated by `just py::gen-herodraft-archive`). It validates
digests, eligible pool, revision and requested draft ID, and verifies metadata
ID-to-slug coverage. Catalog, recognition and lineage checks run only within the
snapshot's game; a game missing from the archive is `unsupported_game`.
`presentationForConfiguration` then picks the Dota adapter, or the Deadlock adapter
for a `deadlock` catalog version the archive ships; anything else gets no
presentation. Grids intersect the snapshot pool, so newer metadata cannot expand
eligibility. Catalog-scoped lookup never borrows another catalog's hero for a
colliding integer ID.

Standalone, bracket and Discord Activity entrypoints use this same shell. Every
authoritative full state (REST, WS bootstrap, reconnect, replacement/reset) is
re-evaluated. Unsupported transitions revoke acceptance, unmount stale surfaces,
clear confirmations, dismiss only draft-owned toasts and invalidate captured
mutation tokens. A later supported state can recover without reviving old
callbacks or replaying a toast. Ordinary accepted updates keep chat mounted;
revision changes remount content. Activity recovery overlays stay below its header.

Stored `radiant|dire` / `is_radiant` side values remain transport slots, not draft
priority or proof of Deadlock faction meaning. Deadlock shows the preset's neutral
`Side A`/`Side B` labels; DraftForge does not infer Amber or Sapphire. Timeline is
first-pick-left; completion retains stored-side ordering. Dota shows five players
per side and Deadlock six (captain plus five).
Presentation grants no permission: captain-only mutations, teammate selection,
spectators, clocks, team-chat privacy and membership tenure remain server-controlled.

### Deadlock presentation

`presentation/deadlock.ts` builds the presentation from the snapshot's eligible
pool only: names from the catalog, one "Heroes" group, case- and accent-insensitive
search, hero image URLs and the snapshot's side labels. Images come from the
community [deadlock-api](https://deadlock-api.com) asset host,
`https://assets-bucket.deadlock-api.com/assets-api-res/images/heroes/`: the icon is
`<stem>_sm.webp` (128×128) and the portrait is `<stem>_card.webp` (280×380). The
stem is the catalog slug, except for seven heroes whose asset files keep an older
internal name (`atlas` → `bull`, `dynamo` → `sumo`, `forge` → `engineer`,
`ghost` → `spectre`, `krill` → `digger`, `orion` → `archer`, `viper` → `kali`);
`deadlock.ts` holds that map. Catalog hero records stay `{id, slug, name}`.

As for Dota, icons appear in the grid, confirm dialog, toasts, suggestion menu,
chat, completion view and history, and portraits in the pick/ban panel. The shared
`HeroImage` renders an `<img>` when a URL exists. With no URL, or when the image
fails to load (`onError`), it renders a tile with the hero's full name (`role="img"`,
labelled and titled with the name, clamped to fit), so heroes that share an initial
stay distinguishable. An unknown ID renders a `?` tile labelled "Unknown Hero".
Nothing falls back to `/placeholder-hero.png`. Side colours come from the
`--side-first` and `--side-second` tokens. There is no Deadlock-specific modal, grid
or chat; picks, bans, suggestions, team-chat privacy, reconnect and spectating work
as for Dota.

Inside the Discord Activity, image `src` attributes are rewritten through the
`/external/deadlock` mapping (see [Discord Activities](../development/discord-activities.md#external-image-mappings)).

**Asset decision.** Portraits are hotlinked from the deadlock-api asset host, not
hosted or vendored by DraftForge. The images are Valve game art; the host publishes
no terms and no permission from Valve or the host is asserted. The host has moved
once already (`assets.deadlock-api.com` no longer resolves), so a host change shows
full-name tiles until the base URL is updated. Playwright stubs the host, so tests
never depend on it.

### Choosing a preset

Owners pick a preset with the **Hero draft preset** field in their existing
settings forms (no nested form):

| Owner | Where | Saved as |
|-------|-------|----------|
| Event | Create and edit event, Tournament tab (with draft settings) | `hero_draft_config` |
| Series (repeater) | Edit repeating event, Tournament tab | `hero_draft_config`, copied to its events |
| Organization | Organization settings, event defaults, Tournament section | `hero_draft_config` |
| Tournament | Tournament settings, configuration section after the draft settings | `draft_options.hero_draft_config` |

The options come from `GET /api/herodraft/options/?game_type=` for the form's game.
Each option names the events and editions that used the order and its action
count, for example "College Deadlock DCS Season 3, Playoffs — 18 actions". Under the
select, the details list every provenance record (source link, retrieval date,
extract digest prefix and limitations), "Not Valve-official; not endorsed by the
organizer.", the side labels and the pool size with its catalog build, followed by
the coverage notices. A badge shows the stored selection's status: Current,
Superseded by a newer version, withdrawn, the invalid-status message, or "Required
for Deadlock hero drafts". Hints appear when auto-create is on without a Deadlock
preset (tournament form) and when the preset's team size differs from players per
team (event forms). With no presets for the game the field shows the blockers
instead of a select.

The server is authoritative. Field errors come back as detail strings on
`hero_draft_config` (nested under `draft_options` for tournaments) and are shown on
the field. Event create sends `hero_draft_config` only after the user picks one, so
an untouched form still inherits the organization default; edit forms send it only
when it changed, so a stored selection the client cannot parse is kept when other
fields are saved. Switching the game type resets the field to the organization
default for the new game on create, and to no preset on edit. A failed Start Draft
shows the status message for its configuration code. Dota-only lobby modes are
unaffected.

### Provenance register

Executable orders live in `backend/draft/catalogs/data/orders.json` with one
provenance record per edition and stage. Identical sequences are stored once and
keep every edition's record. `candidates.json` is empty. Here A/B mean the
first- and second-picking slots; `b` = ban and `p` = pick. Each token is one
action, including consecutive picks.

```text
deadlock-order-16 v1 (preset deadlock-16):
Ab Bb Ap Bp Bp Ap Ap Bp Bb Ab Bp Ap Ap Bp Bp Ap
sequence SHA-256: 128cc653a1470eb50b55069cdb3b36b0cef177464dae2ffe944fdeab497fdde3

deadlock-order-18 v1 (preset deadlock-18):
Ab Bb Ab Bb Ap Bp Bp Ap Bp Ap Bb Ab Bp Ap Ap Bp Ap Bp
sequence SHA-256: 6b6434ee4724a1238c369c812cc1b904cd1cb1edb42cf83fa8558fe961b6dea5
```

| Edition/stage | Source and section | Order | Pinned by |
|---------------|--------------------|-------|-----------|
| College Deadlock DCS Season 3 group stage | [Organizer rules](https://collegedeadlock.com/rules/season-3), §5.5.3 | 16 | Extract `dcs-season-3-5.5.3.txt`; [archive capture](https://web.archive.org/web/20261210163617/https://collegedeadlock.com/rules/season-3); page unversioned |
| College Deadlock DCS Season 3 playoffs | Same page, §5.5.3 | 18 | Same extract and capture; sole source for this order |
| Asia Pacific Pro League Season 1 | [Rulebook mirror](https://liquipedia.net/commons/images/7/7b/Deadlock_Asia_Pacific_Pro_League_Season_1_Rulebook.pdf), §8.4 p.3 | 16 | v1.0.0; extract `apl-season-1-8.4.txt` |
| Asia Pacific Pro League Season 2 | [Rulebook mirror](https://liquipedia.net/commons/images/f/f7/Deadlock_Asia_Pacific_Pro_League_Season_2_Rulebook.pdf), §8.4 pp.3–4 | 16 | v1.0.2; extract `apl-season-2-8.4.txt` |

All sources were retrieved on 2026-12-10 and compared step by step with the stored
sequences. Extracts live in `backend/draft/catalogs/data/sources/`, and each
provenance record's `source_digest` is its extract's SHA-256. A test checks every
extract against the records that cite it.

```text
dcs-season-3-5.5.3.txt  3889967157cea7d7aa70741c3afd29c1d36fd99b701294af167e7933df5c9cfa
apl-season-1-8.4.txt    cdd400194c9c0b6c2b7c4ccd2eccdb3154c4a2c9811c4e0c531378f77db4ec7d
apl-season-2-8.4.txt    7ef207e1ba00182afff6436a63cc5b797c4636d71e36619148abebd82fd09701
APL Season 1 PDF        023377882c3d58f9a0d2ab01ba9744ee67be6df79302eb8aa67fa2ce8e821e43
APL Season 2 PDF        ecbb15c7dfda4f8fe32bc0badfde16cfff826eca80cc54d11191fb533c52de77
```

The DCS page carries no version, and its §8.7 lets the organizer change rules at
any time; the extract and the archive capture pin what was read. The APL rulebooks
are organizer-authored but were obtained from a Liquipedia Commons mirror.

These orders describe **ordinary pick/ban actions only**, not full rulebook
compliance. DCS seed/loser draft priority (§5.5.4) and emergency-substitute
first-ban forfeiture (§2.6.4) are not implemented; exceptional skipped bans remain
future work. The DCS order is independent of map side, and APL's numbered teams do
not establish Amber/Sapphire factions, so sides stay neutral.

#### Eligibility

Both presets use the same pool: the 42 heroes of catalog `deadlock@1`. DCS Season 3
has no hero-pool clause; §5.5.9 disables duplicate heroes and §6.3 requires the
up-to-date game version. APL §10.5 disables duplicate and experimental heroes, and
§9 requires the latest game version. Neither organizer publishes a hero-ID list or
defines "experimental". DraftForge reads experimental as the game's in-development
flag and excludes heroes 86 and 88; no primary source shows them in DCS or APL
play. The pool is today's released roster, not the roster at the time of each
event (`eligibility_mode: "current_pool"`).

#### Deadlock catalog `deadlock@1`

The catalog is built offline from three files of
[SteamDatabase/GameTracking-Deadlock](https://github.com/SteamDatabase/GameTracking-Deadlock)
at commit `741383d8ab9953c63d42ebff59b51ea180805e1f` (build 6899, SourceRevision
11312395, version date Dec 06 2026), retrieved 2026-12-10. The repository carries no
license.

| File | SHA-256 |
|------|---------|
| `game/citadel/pak01_dir/scripts/heroes.vdata` | `08f2549529135386935ab358b572c5abc0eca578e8d64e39bd8b6ec5317d6108` |
| `.../citadel_gc_hero_names_english.txt` | `d270ce41b8b4bcc1b92f5657301d0634701cb28dbd85d303f4e0bc65292c6e9b` |
| `game/citadel/steam.inf` | `cd188d51c5e0870f4e1aded246f0b67d9fd0d194c436d75fb2185b3900e533b0` |

It holds the 42 released heroes, with normalized digest
`e068be88c995ae03dc1d812401c091705b8aa8e661971efbf770a97aa11a6fee`. Slugs are the
class name without `hero_` (`inferno`, `gigawatt`, …) and names come from the
English localization. The manifest lists the 25 excluded heroes with a reason: one
`debug_only` (55), one `not_released` (46), two `in_development` (86, 88) and 21
`disabled`. No live API (deadlock-api, statlocker) is used at import or at draft
creation.

For comparison, the Dota compatibility manifest records dotaconstants **10.7.0**,
retrieved `2026-12-01`, at
<https://registry.npmjs.org/dotaconstants/-/dotaconstants-10.7.0.tgz>.
Its `source_digest` fingerprints `heroes.json` (not the tarball):
`a975b2272938b732b27a7c53c526bfcdf8377d68859457cd33b47a4d993bbb3a`;
normalized catalog digest:
`7259f028daaa3aaefa7c12eda2a6b2ab759188d7c9c89eb4939266c191c68f99`.
It preserves `DOTA_RULES` at `b5b843a987e1694d3a67cae01cbba4e3bc20c67e`.
The dependency declares MIT; that is not an independent grant of Valve game-data
or artwork rights. Existing Dota presentation is unchanged, not newly licensed.

#### Top events checked

These leading events were checked on 2026-12-10. None publishes a quotable
step-by-step order, so none adds a preset or a provenance record. The A-Tier list
came from a search summary of Liquipedia's
[A-Tier tournaments](https://liquipedia.net/deadlock/A-Tier_Tournaments) page, which
refused a direct fetch.

| Event | Checked | Finding |
|-------|---------|---------|
| Deadlock Night Shift | [Liquipedia event page](https://liquipedia.net/deadlock/Deadlock_Night_Shift/66/NA); [EDL news, Oct 25 2026](https://edl.gg/news/3-ban-draft) | No up-to-date rulebook. A three-ban format opening with two ban rounds is reported, without a step order |
| 1win tourney series | [1win Tourney 03 open qualifier](https://challonge.com/1winOQ3) (search summary) | Draft delegated to a statlocker "3 bans" preset; no sequence stated by the organizer |
| Death Slam | [DSI rulebook](https://dse.gg/dsi/rulebook) §6.2; [APAC rulebook](https://dse.gg/apac/rulebook) §6.10; [code of conduct](https://deadlockdeathslam.com/code-of-conduct) | A drafting website or statlocker "Competitive (2 Bans)"; only counts are given (16 decisions; 6 picks and 2 bans per team) |
| R1 Tourney | [Liquipedia](https://liquipedia.net/deadlock/R1_Tourney_DeadLock/01); [open qualifier rules](https://challonge.com/R1_tourney_OQs1) | Delegated to statlocker and a Telegram post; no sequence |
| Guildlock Invitational | [Liquipedia open qualifier](https://liquipedia.net/deadlock/Guildlock_Invitational/2026/Open_Qualifier) | Format only; no rulebook found |

The [statlocker draft tool](https://statlocker.gg/draft) renders client-side and is
a mutable third-party setting, not an organizer-published sequence, so it is not
evidence. Smaller community events that do publish orders were not evaluated as
leading events.

#### Release gates and coverage notices

PR2's three release gates are closed by committed evidence. They close together:
the registry rejects a partial closure. Each closed gate corresponds to a catalog
flag with this meaning:

| Release gate (closed) | Flag | What it means |
|-----------------------|------|---------------|
| `deadlock_catalog_unverified` | `catalog_verified` | An operator ran the importer's `--check` against the three files fetched at the pinned commit (blob IDs and SHA-256 recorded); command, date and result are in the manifest `verification` record. A test ties the manifest digests to the loaded catalog. CI does not re-derive the catalog. |
| `deadlock_eligibility_unverified` | `eligibility_verified` | The pool comes from a stated, cited policy (`eligibility_policy`) and is visible per preset. It is not organizer approval of an ID list. |
| `deadlock_asset_terms_unverified` | `terms_verified` | The terms covering what ships (numeric IDs and display names, no art) were read and cited with URL, section and retrieval date in `data_terms`, and no art ships. `asset_terms` records the hotlinked portrait host. |

The remaining limitations are open `coverage` notices. The picker and options
endpoint show them; they never hide presets.

| Coverage notice | Meaning |
|-----------------|---------|
| `deadlock_top_event_coverage_incomplete` | Only DCS Season 3 and APL Seasons 1–2 publish a quotable order; see [top events checked](#top-events-checked) |
| `deadlock_eligibility_not_organizer_approved` | The pool is derived from released game data; no organizer publishes an ID list |
| `deadlock_source_unversioned` | The DCS rules page is unversioned; the order is pinned by an extract digest and an archive capture |

**Names and IDs terms.** The cited terms are Steam Subscriber Agreement
§2.D, §2.F and §2.G (revision dated September 10, 2026) and the Valve video policy,
both retrieved 2026-12-10. To withdraw Deadlock names and IDs, revert the
commit that enables the presets ("enable College Deadlock S3 draft order
presets"): it restores the candidates, the `imports/` catalog location and the
release gates, and regenerates the archive. Re-adding a release blocker alone is
not enough: with presets present the registry raises `invalid_registry`. After the
revert, stored `deadlock-16@1` and `deadlock-18@1` selections read as invalid.

**Immutability.** Never overwrite a shipped catalog, order or preset version.
Adding a provenance record for an existing sequence, changing the pool or changing
the catalog means a new preset version that the old one names as its `successor`;
withdrawal without a successor is also allowed. Stored owner selections are not
rewritten, and existing snapshots keep rendering from the archive. Synthetic fixture
profiles prove infrastructure only; they never satisfy these gates or appear in
production options.

#### Importing the Deadlock catalog

The importer (`backend/draft/catalogs/import_deadlock.py`) works offline on files
the operator downloads at a pinned GameTracking-Deadlock commit. It never fetches.

```bash
just py::import-deadlock-catalog \
  --vdata heroes.vdata \
  --names citadel_gc_hero_names_english.txt \
  --steam-inf steam.inf \
  --commit 741383d8ab9953c63d42ebff59b51ea180805e1f \
  --retrieved-at 2026-12-10            # add --check to compare without writing
```

- **Write mode** writes the catalog to `backend/draft/catalogs/data/deadlock-v1.json`
  and the manifest (file blob IDs, sizes and SHA-256, steam.inf fields, normalized
  digest, importer version, excluded heroes with reasons) to
  `data/imports/deadlock-v1.manifest.json`. `--catalog-dir` moves the catalog;
  `--out-dir` moves both. Editorial fields (`eligibility_policy`, terms, `*_verified`,
  `include_in_development`, `notes`, `verification`) carry over from the committed
  files.
- **`--check`** rebuilds from the inputs and diffs against the committed files.
  It exits 0 with "match the pinned sources", or prints the diff and exits 1. The
  operator records a match in the manifest `verification` record (command, inputs,
  date, importer version, source commit, normalized digest, files, `result:
  "match"`).
- A later write with any changed input clears `verification`, sets
  `catalog_verified` to false and prints a notice to run `--check` again.
- **Placement.** The registry loads only `data/*-v*.json`, not subdirectories, so a
  catalog kept in `data/imports/` is never loaded or exported. A catalog stays
  there while release gates are open and moves to `data/` only when the presets
  are enabled. The test-db hash skips `data/` subdirectories.
- The importer writes only `deadlock-v1`. A roster change after release needs a
  new catalog version and new preset versions, per the immutability rule.

After any change to catalogs, orders or presets, regenerate the bindings with
`just py::gen-herodraft-config` and `just py::gen-herodraft-archive`, and run the
registry, release-contract and importer tests.

### Controlled deployment and remaining work

1. Deploy backend and frontend together. Clients from PR2 onward render a Deadlock
   snapshot their bundled archive does not know as a neutral recoverable state;
   they show the draft after a refresh to the new assets. Clients older than PR2
   interpret every numeric ID as Dota, so a cache-busted frontend rollout is still
   required.
2. Legacy Deadlock owners with auto-create on and no preset keep reporting
   `deadlock_preset_required` until an owner picks a preset.
3. Custom ordering saved and reused as templates, and exceptional skipped-ban
   handling, are future work; there is no fallback to an organizer-defined order.

## Testing

### Backend Tests

```bash
just test::run 'python manage.py test draft.tests.test_hero_consumers draft.tests.test_hero_stale_connection draft.tests.test_draft_tick -v 2'
```

Key test: `test_pause_resume_timing_adjustment` - verifies that pause duration + countdown is correctly added to `started_at`.

Chat tests:

```bash
just test::run 'python manage.py test draft.tests.test_hero_chat_models draft.tests.test_hero_chat_functions draft.tests.test_hero_chat_tenure draft.tests.test_hero_chat_consumers draft.tests.test_hero_chat_leaks -v 2'
```

`test_hero_chat_leaks` and the consumer tests check every way team chat could reach the wrong user: REST and SSR responses, history, live frames, logs and spans, Discord Activity sockets, roster changes and staff accounts.

Preset, catalog and Deadlock tests:

```bash
just test::run 'python manage.py test draft.tests.test_catalog_registry draft.tests.test_configuration_release_contract draft.tests.test_deadlock_catalog_import draft.tests.test_fixture_registry -v 2 --parallel auto'
```

### Frontend E2E Tests (Playwright)

```bash
just test::pw::spec deadlock-full-draft       # Six-a-side Deadlock draft: text tiles, chat privacy, reconnect, spectator, completion
just test::pw::spec deadlock-preset-controls  # Preset picker on events and tournaments
just test::pw::spec configuration-api         # Public options and owner selection API
```


```bash
just test::pw::spec websocket-reconnect-fuzz
```

Fuzz tests verify:
- Timer pauses immediately on disconnect
- Timer resumes correctly after reconnection
- State is maintained through connection drops
- Rapid reconnect cycles don't cause issues
