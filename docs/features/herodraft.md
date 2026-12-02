# Hero Draft (Captain's Mode)

The Hero Draft system implements Dota 2's Captain's Mode for tournament matches, allowing team captains to ban and pick heroes in real-time via WebSocket.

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
4. **Drafting** - 24 rounds of bans and picks with timers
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

Returns full draft state including teams, rounds, and current phase.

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

## Shared foundations and game support

!!! warning "Dota only in PR1"

    The shared-foundations PR does **not support Deadlock drafts**. Dota remains the
    only production rules definition and presentation adapter. A synthetic second
    catalog exists only in tests; injecting presentation does not enable another
    game or grant mutation permissions.

### Backend rules boundary

`backend/draft/rules/types.py` defines frozen, slotted `DraftRules`: ordered
`hero_ids: tuple[int, ...]` and `sequence: tuple[tuple[bool, DraftAction], ...]`,
where `DraftAction` is `pick` or `ban`. Each sequence boolean selects the first-pick
team (`True`) or second-pick team (`False`), independently of stored side.
`backend/draft/rules/dota.py` owns `DOTA_RULES`, the exact shipped Dota catalog and
24 actions (14 bans, 10 picks), not a refreshed or newly verified patch roster.

`get_draft_rules(draft)` in `backend/draft/rules/__init__.py` unconditionally returns
`DOTA_RULES` in PR1, even for a non-Dota tournament. The package has no runtime ORM,
execution-service or task imports. `backend/draft/services/hero.py` enumerates the
resolved sequence from one to build planned rounds, preserving team ownership and
snapshotted round grace. `backend/draft/services/heroes.py` removes persisted used
IDs from the resolved catalog, preserving catalog order and the list result.

Compatibility exports remain intact: `hero.ALL_HERO_IDS is heroes.ALL_HERO_IDS`
and `hero.get_available_heroes is heroes.get_available_heroes`.
`hero.CAPTAINS_MODE_SEQUENCE` remains an import-compatible mapping derived from
Dota rules. Chat and timeout selection continue using the existing availability
service; chat does not import the execution service.

### Scoped frontend presentation

The public exports live in
`frontend/app/components/herodraft/presentation/index.ts`:

| File | Contract |
|------|----------|
| `types.ts` | Readonly `HeroDraftPresentation`, hero/group records and side descriptors |
| `dota.ts` | `DOTA_PRESENTATION`, the sole production adapter; existing Dota ordering, groups, names, assets and alias/search behavior |
| `context.tsx` | `HeroDraftPresentationProvider({value, children})` and `useHeroDraftPresentation()`; standalone consumers default to Dota |

`HeroDraftPresentation` supplies an ordered catalog (`key`, `heroes`, `groups`,
`getHero`, `matchesSearch`), stored-side descriptors and `rosterDisplayLimit`.
Hero records contain `id`, `name`, `iconUrl`, `portraitUrl` and `groupId`.
`getHero(id)` returns `undefined` when absent. Numeric IDs are scoped to their
catalog: two providers may resolve ID 1 differently. Never cache metadata globally
by numeric ID or fall back to Dota when another catalog lacks a record.

`HeroDraftModal` accepts optional `presentation?: HeroDraftPresentation` and wraps
its private content with the provider **above** all consuming hooks. Existing
callers omit the prop and retain Dota. Grid, timeline, confirmation/toasts,
history/completion and chat suggestion/withdrawal/menu/preview use that scope;
portals retain it, and memoized metadata consumers observe provider updates.
Independently rendered components can be wrapped explicitly.

Fallbacks remain local to each surface: the timeline leaves unknown/null heroes
blank without a portrait; history keeps its null dash and unknown-hero placeholder;
chat keeps its unknown-hero/placeholder behavior; completion retains its existing
unknown labels and icon policy. Do not replace these with a cross-catalog lookup.

Side keys `radiant` and `dire` describe stored `is_radiant === true` and `false`,
not pick order. Descriptor labels/classes do not change choice payloads. Timeline
keeps first-pick-left ordering; completion keeps radiant-left ordering; history
sorts by round number. Classes are trusted, bundled semantic tokens, not CSS supplied
by an organizer or server. The Dota roster limit is five: captain plus at most four
noncaptains. The noncaptain limit is `Math.max(0, rosterDisplayLimit - 1)`;
suggestion-avatar stack caps are separate and unchanged.

### Unchanged production contracts

PR1 adds no migration, persisted configuration, API field, route, consumer, store
or game selector. HTTP GET and WebSocket continue sharing `/api/herodraft/<id>/`;
there is no `/ws/` route. Existing creation, ready/roll/choice/pick/availability,
reset/pause/resume/abandon/event endpoints and response status behavior remain
unchanged. Hero IDs remain numeric; side/order request values remain
`radiant|dire` and `first|second`. Clock anchors, reserve accounting, subscriptions,
reconnect, pending ACK handling and suggestion replay are unchanged.

Presentation is not authority. Teammate selection remains distinct from captain
confirmation; paused, unavailable and spectator restrictions still apply. Team
suggestions, withdrawals and history retain server-resolved membership, delivery
checks and tenure boundaries; staff status alone grants no team-chat access.
No catalog data is added to chat frames, and cache invalidation and after-commit
reset/broadcast behavior stay unchanged.

## Follow-up series contracts (not implemented in PR1)

The series has three independently buildable/testable slices. PR2 depends on PR1;
PR3 depends on PR2. Later PRs remain **drafts until their prerequisites merge**.
The contracts below are a tracked handoff, not a claim of shipped Deadlock support.

### PR2: configuration, snapshots and backend execution

- Add validated configuration through organization defaults, repeaters (including
  cascade), events and tournament draft options. Preserve changed-field-only
  updates and future-tournament sync; event edits must not silently mutate a running
  draft. Hero-draft format is separate from Dota-only lobby modes.
- Use a bundled, versioned pinned catalog and organizer-defined pick/ban order unless
  an exact sourced preset is verified. Validate schema/version, game/catalog/format
  agreement, positive unique IDs, field ID ranges, teams/actions, bounded sequence,
  available unique hero count and picks matching configured team size. Initial
  Deadlock scope is six players per team; Dota retains its current five-pick format.
  Use Pydantic-first validation, synchronized Zod and field-level API errors; no
  organizer-supplied asset URLs or general executable rules language.
- Persist an immutable-in-use draft snapshot of game, catalog key/version, eligible
  IDs, format key/version and resolved sequence. Backfill **all** historical drafts
  to the Dota behavior they actually used, including drafts in mislabeled non-Dota
  tournaments. Never infer historical identity from tournament game alone. Cover
  public/internal creation, auto-create, team-slot replacement and direct fixture
  constructors. Append migrations and update affected `migrations/max_migration.txt`.
- Same-catalog explicit reset/team replacement may adopt validated format/order and
  timer settings. Catalog identity is game, catalog key/version and eligible-ID set.
  Any identity change or invalid settings must reject atomically **before** deleting
  rounds/events, changing teams/timers/configuration or broadcasting, through both
  public reset and internal team-replacement paths. Preserve numeric-ID chat history,
  suggestion replay and continuing membership tenure. Catalog conversion requires a
  **new draft**, not an in-place reset or silent chat deletion. Terminal slot removal
  may still delete its draft.
- Validate catalog eligibility and availability inside the locked submission service,
  shared by direct callers, HTTP, suggestions and timeout selection. Unknown catalog,
  version or configuration fails closed rather than selecting Dota.

PR1 preserves two **pre-existing defects**, owned by PR2: creation paths lack a
proper game/configuration eligibility gate, and direct `submit_pick` lacks the
catalog-availability validation performed by HTTP. The unconditional PR1 resolver
preserves these behaviors; neither is evidence of Deadlock support or a PR1 fix.

### PR2: mandatory frontend compatibility gate

Before exposing Deadlock backend execution, ship additive `draft_config` in every
complete REST/WS snapshot, with game type, catalog key/version, format key/version,
team size, authoritative eligible hero IDs and side labels. Keep `game` as match PK;
server rounds remain the execution order. Update serializers and Zod together.

The shared frontend gate must accept only an **explicitly supported Dota**
game/catalog/version/format combination until PR3. Missing, malformed or unsupported
configuration must show a neutral unsupported state, with close/back navigation:
**no missing-config Dota fallback** after this response contract ships. A supplied
presentation prop cannot bypass compatibility checks.

Gate standalone, bracket, activity and embedded entrypoints plus nested chat,
preview, history, completion and hero-name toasts. Re-evaluate authoritative full
snapshots on REST load, WS initial state, reconnect and every replacement/reset.
On loading/incompatibility transitions, unmount stale catalog surfaces, clear stale
selection/confirmation and suppress stale toasts. Check compatibility again at
**mutation dispatch**, including pending draft/chat handlers, not merely by disabling
buttons. Retain transport/reconnect so a later compatible snapshot can recover.

Acceptance must include colliding numeric IDs, unsupported Dota versions/formats,
missing/malformed config and supported-to-unsupported replacement with an open
confirmation. Reset tests must prove catalog-change rejection leaves rounds,
events, teams, timers, snapshots, chat/tenure and broadcasts unchanged, including a
historically Dota-configured draft in a Deadlock tournament. Same-identity resets
must remain usable. PR2 can ship backend execution plus this gate independently;
it does not yet provide a usable Deadlock screen.

### Research and release gates for PR2

Prior investigation inspected the community endpoint
<https://api.deadlock-api.com/v1/assets/heroes/1> for a character record and image
metadata. **This is not an official Valve API or a license grant.** A complete
eligible roster, collection/filter semantics and a current tournament order were
not verified; no universal official Deadlock order is established by this work.

Before releasing PR2, verify the complete pinned eligible roster, numeric ID ranges,
source/asset provenance, redistribution/hosting terms and update procedure. Record
source URLs, retrieval date and version in import metadata. Verify any named
preset's complete order against a readable authoritative source; otherwise require
an explicitly organizer-defined order, not a guessed default or hero count. Do not
fetch mutable upstream catalogs/assets during draft creation. PR3 also requires
approved usable icon/portrait assets before claiming UI completion.

### PR3: Deadlock presentation and event controls

Extend PR2's compatibility policy with a bundled, approved, version-matched Deadlock
adapter; do not bypass it. Intersect catalog records with authoritative eligible
IDs before removing used heroes. Missing metadata remains neutral, never another
catalog's character. Use six-player roster presentation, received server rounds
and neutral Team A/Team B labels unless sourced side semantics justify alternatives.
Legacy `radiant|dire` values remain storage/transport keys, independent of pick order.

Expose validated format/order, timers and auto-create controls through event,
default, repeater and tournament workflows. Reuse existing form sections without
nested forms, surface API field errors, and explain catalog-change rejection and
allowed format/timer adoption on reset. Preserve Dota-only lobby restrictions.

Reuse the shared modal, chat, suggestions, history, completion, clock and transport:
no parallel store, engine, route or 3D renderer. Add isolated six-player fixtures and
end-to-end coverage from event configuration to draft completion for standalone,
bracket and activity entrypoints, including two captains, teammates, opponent
privacy, spectators, reset/reconnect and timing. Keep Dota demos as Dota examples.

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

### Frontend E2E Tests (Playwright)

```bash
just test::pw::spec websocket-reconnect-fuzz
```

Fuzz tests verify:
- Timer pauses immediately on disconnect
- Timer resumes correctly after reconnection
- State is maintained through connection drops
- Rapid reconnect cycles don't cause issues
