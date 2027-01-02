# Event System

Schedule recurring events with Discord integration, automated signups, and tournament auto-creation.

## Overview

Organizations create one-off or recurring events that automatically generate tournaments. Players RSVP, admins approve/confirm attendance via roll call, and tournaments start with the confirmed roster.

- **Recurring event series** with configurable frequency (daily, weekly, bi-weekly, monthly)
- **Discord integration** — scheduled events, signup sync, channel announcements, attendance confirmation
- **Organization event defaults** — pre-fill event config from org-level settings
- **Repeater subscriptions** — subscribers get a Discord DM reminder to sign up before each series event
- **Waitlist** with automatic promotion when slots open
- **Roll call** page for confirming player attendance before tournament start
- **End time, Complete and host/helpers** for multi-day events, closing an event and crediting who ran it

<figure markdown="span">
  ![Event Creation Demo](https://assets.kettle.sh/draftforge/gifs/event_creation.gif){ width="400" }
  <figcaption>Creating a recurring weekly event with Discord integration</figcaption>
</figure>

[:material-play-circle: Watch event creation demo](https://assets.kettle.sh/draftforge/videos/event_creation.webm)

---

## Supported Games

Events are typed by `event.game_type` (set at event creation, immutable thereafter):

| Game | `game_type` | Profile model | Web signup | Discord signup |
|---|---|---|---|---|
| Dota 2 | `1` | `PlayerDotaProfile` | ✓ (full modal) | ✓ |
| Deadlock | `2` | `PlayerDeadlockProfile` | partial — Friend ID only today | ✓ (full modal) |

The signup-modal field set is selected by `game_type`. Most rank/skill fields are **Dota-only**:

- **Profile fields** (Dota-only): `positions` (carry/mid/offlane/soft_support/hard_support priorities 0–5), `rank_status` (active / previous / never), `rank_medal` (e.g. "Legend 4"), `battle_cup_tier` (1–8), `rank_screenshot`, `battlecup_screenshot`.
- **Profile fields** (Deadlock-only): `rank` (free-text), `rank_date`.
- **Player field** (shared): `steam_account_id`, the Steam Friend ID. It is stored once per player on `CustomUser.steam_account_id`, not on a game profile. A signup fills it when it is empty, accepts the same value again, and refuses a different value ("Your Friend ID is already set to X; change it from your profile"), unless Steam reported the stored ID as not found, in which case the new value replaces it. Changing it is a profile or admin edit. A self-set ID must belong to a real Steam account and stays unverified until staff check it; see [Steam Friend ID verification](steam-friend-id.md).
- **Event-config flags** (Dota-only): `allow_active_mmr`, `allow_previous_rank`, `allow_battlecup_rating`, `min_mmr`, `require_mmr_verified`, `discord_require_rank_screenshot`, `discord_require_battlecup_screenshot`.

!!! note "Deadlock web parity"
    The web signup modal currently only renders the optional Friend ID section for Deadlock events. The full Deadlock rank/date capture lives on the Discord side today (`PlayerDeadlockProfile` direct write). Web parity is tracked as a follow-up.

---

## Features

### Event Creation

Events are created from the organization page via a tabbed modal:

- **Event tab** — name, tournament config (game, draft type, bracket), schedule
- **Discord tab** — scheduled event creation, signup sync, channel picker, reminders
- **Recurring toggle** — converts to an EventRepeater with frequency/day/time

Recurring events automatically generate individual events based on the schedule, each inheriting the repeater's configuration.

For Dota 2 the configuration includes the hosted-lobby settings (off, manual or automatic lobbies; match start; region; the lobby info DM) and the **lobby password**: fixed (typed by staff on the series or event) or random (generated once per event). Every lobby of an event uses its one password; registered players (approved or confirmed signups, or rostered on a team) see it on the event page ahead of time. Each event copies these settings onto its tournament. See [Dota 2 lobbies: Event lobby passwords](planned/dota-lobbies.md#event-lobby-passwords).

### My events on the home page

Signed-in organization staff see a **My events** panel at the top of the home page, above the marketing content. It lists the active events (`upcoming`, `signups_open`, `roll_call`, `in_progress`) of every organization where they are owner, admin or staff, plus events in leagues they admin or staff. Everyone else, including a host or helper with no such role, sees the home page without the panel. Site admins see it only for organizations and leagues where they hold a role. See [who gets which buttons](../dev/auth/roles.md#my-events-panel-home-page).

Each row shows the event's organization, start time, state and signup counts. It also marks an event past its start or end time, signups waiting for approval, and a planned signup opening. One button takes the event's next step:

| State | Button | What it does |
|---|---|---|
| `upcoming` | **Open Signups** | Opens signups at once, with no confirmation |
| `signups_open` | **Start Roll Call** | Asks for confirmation, then goes to the roll call page |
| `roll_call` | **Open Roll Call** | Goes to the roll call page |
| `in_progress`, viewer may complete it | **Complete** | Asks for confirmation, then [completes the event](#completing-an-event) |
| `in_progress`, viewer may not complete it | **Open Tournament** | Goes to the tournament; no button if the event has none |

!!! note "Open Signups overrides a planned opening"
    If the event is set to open signups automatically later, pressing **Open Signups** opens them now.

The panel shows at most 5 events, in this order:

1. Events that have not started yet and are scheduled within 24 hours of now, before or after.
2. Events past their end time, in roll call, or started within the last 24 hours.
3. Events with signups waiting for approval.
4. All other active events.

Within each group, the event scheduled closest to now comes first. When there are more than 5, **See all events** links to the full list.

Organization staff can also **Edit** an event from its row. With no active events, the panel offers **Create Event** to organization staff. Cancel, Delete and Reopen stay on the event page, which the event's name links to.

### Organization Event Defaults

Org admins configure default settings per organization in the **New Event Defaults** sections of the [organization settings modal](organization-settings.md#the-settings-modal), opened from the cog in the organization header. Org staff who are not admins cannot edit them. When creating new events, the form pre-fills from these defaults — no need to re-enter Discord channels, tournament config, or approval settings each time.

Max players and the [roster settings](events/rosters.md#configuring-rosters) are copied too, so a new event starts with the default rosters, gates and special seats.

Ready check settings (Mandatory RSVP Confirmation, its timings and the start cull) can be saved as defaults too. The create form copies them, including `roll_call_enabled` and `roll_call_mode`, but never `auto_confirm`. See [Mandatory RSVP Confirmation](events/roll-call.md#mandatory-rsvp-confirmation).

### Extra Sessions on a Series

From a series page (`/event-series/{id}`) org staff can add an **extra session attached to the series** — one event scheduled outside the series' recurrence, at a time they pick. It is fully part of the series: it carries `event_repeater`, so it inherits the series' tournament template, signup rules and Discord config. Subscriber reminders, the Discord *Notify Me for Future Events* button and every other reminder work on it exactly as they do on a generated occurrence. The UI labels the button *Add one-off event* and badges the result **One-off**.

What sets it apart is `Event.is_off_schedule`, which `create_off_schedule_event` sets on the row. The flag means "attached to the series, but not produced by its schedule", and it keeps the series' realign and config cascade off the event (see [Event Reminder Scheduling](../architecture/event-reminder-scheduling.md#realign-on-edit)):

- Editing the series' day, time or frequency never deletes or moves it.
- Editing the series' name, tournament config or Discord settings never overwrites the values chosen for it.

Every config field on the create form is optional and prefilled from the series, so an untouched submit reproduces the series' own settings at the chosen instant. Two timestamps are rejected with `409 Conflict`: one that already has an event in this series, and one that is a real upcoming occurrence of the schedule. A past timestamp, or one past the series' `ends_at`, is a `400`.

!!! note "Not the same as a one-off event"
    Elsewhere on this page "one-off"/"single event" means an event created with **no** series — that is what `discord_signup_reminder` is rejected for. An extra session is the opposite case: it belongs to a series and is only off that series' *schedule*.

### Series Reactivation

Pausing a series (`is_active = false`) stops event generation. **Reactivate** turns it back on and realigns in one step, so a paused series doesn't come back with a mix of stale and fresh rows:

1. `is_active` is set back to `true`.
2. Upcoming events are realigned against the *current* schedule. Rows that no longer match a scheduled occurrence are torn down only when they have no signup ledger entries; record-bearing rows keep their timestamp. Missing occurrences are generated.
3. Off-schedule extra sessions are left alone.

The response carries `created_count` plus a message that distinguishes "no new events were due" from "the series' end date has passed", so the page can say which of the two happened. A `PATCH` that flips `is_active` from `false` to `true` realigns identically — `is_active` is part of the schedule-change snapshot that `perform_update` compares.

While a series is paused, realign is skipped entirely rather than run against a schedule that generates nothing — otherwise it would simply delete the series' remaining events.

### Deleting a Series

Deleting a series (`events.event_lifecycle.teardown_event_repeater`) processes its `upcoming`, `signups_open` and `roll_call` occurrences, including past-dated and off-schedule ones:

- Any occurrence with a signup (including only cancelled, rejected or dropped signups) or historical signup ledger entries is **cancelled and kept**. Its signups and history remain.
- Genuinely empty occurrences, with neither signups nor ledger entries, are deleted.
- The processed active occurrences' linked tournaments and live Discord scheduled events are removed. `in_progress`, `completed` and already-`cancelled` occurrences are kept without this cleanup.
- All retained occurrences become standalone events when the series is removed.

Schedule realignment separately protects every stale upcoming occurrence with ledger entries. It logs `realign_skipped_signup_records` and leaves the event's timestamp unchanged. The usual upcoming configuration cascade still applies: preservation does not mark the occurrence off-schedule or freeze its settings. A legacy signup without any ledger entries does not gain this particular realignment protection.

### Cancelling or deleting an event

**Cancel** is available to event staff in `upcoming`, `signups_open` and `roll_call`. It keeps every signup's ID, status, commitment and line position, closes ready checks, removes the linked tournament, voids attendance outcomes and removes the live Discord scheduled event after commit. Each non-removed signup receives an `event_cancelled` ledger entry; cancelled, rejected and dropped signups remain but do not receive that entry. Repeated cancellation fails without adding entries; reopening and cancelling again records a new cycle.

**Delete** requires organization staff. An ordinary DELETE returns `409 {"error": "has_signup_records", "count": N}` when the event has any ledger entries. This historical record count includes event-only entries and history of deleted signups; it is not the active signup count shown on the page. Only an organization administrator (including its owner or site staff) may explicitly send `?confirm=true`. The browser requires the event's exact name before this second, permanent action and offers cancellation instead wherever the lifecycle allows it. A true confirmation requires administrator access even on an empty event.

Confirmed deletion removes the live event and its signups, but keeps existing ledger IDs and snapshots. It does not manufacture cancellation records. The ordinary event/history page no longer exists; surviving records remain available in the read-only ledger admin. See [Signup Ledger & Line Position](events/signup-ledger.md) for the staff-only live history and snapshot contract.

The `cleanup_stale_repeater_events` maintenance script also uses shared cancellation: remaining non-removed signups receive system-attributed history, ready checks close, attendance outcomes are voided, and Discord scheduled-event deletion is queued after commit. Maintenance only accepts `upcoming` or `signups_open` events and refuses a linked tournament that has started. Arbitrary ORM cascades and the generic internal transition endpoint do not have these lifecycle guarantees.

### Discord Integration

| Feature | Description |
|---------|-------------|
| Create scheduled event | Automatically creates a Discord scheduled event, only while the event's start time is in the future (Discord rejects past starts); once the start has passed, the Discord Tasks panel shows it as disabled and manual fire is refused |
| Synchronize signups | Keep website and Discord event signups in sync |
| Mark as interested | Players who sign up are marked interested on Discord |
| Signup channel | Post an embed to a channel for reaction-based signups |
| Pre-day announcement | Post a reminder in a channel before the event |
| Signup reminder | DM series subscribers who haven't signed up (recurring series only) |
| Profile reminder | Post a reminder in its own channel, or the announcement channel when none is picked, asking signed-up members to complete the profile details the event requires (such as Friend ID). With neither channel set, the Discord Tasks panel shows it as misconfigured |
| Attendance reminder | Post a reminder N hours before the event in its own channel, or the announcement channel when none is picked. With neither channel set, the Discord Tasks panel shows it as misconfigured. Replies aren't tracked; use the [ready check](events/roll-call.md) to require confirmation |
| New-event post | Series only (*Post new events*): post an embed when the series creates an event, in its own channel or the announcement channel when none is picked |
| Scheduled-event cleanup | Cancelling or deleting an event deletes its Discord scheduled event (`events.tasks.delete_discord_scheduled_event`), so nothing is left orphaned in the guild |

Each post that sends a channel message has its own channel field:

| Post | Channel field | When blank |
|---|---|---|
| Signup post | `discord_post_signups_channel_id` | Announcement channel while the pre-day announcement is on; otherwise not posted |
| Pre-day announcement | `discord_announcement_channel_id` | Not posted |
| Attendance reminder | `discord_confirm_attendance_channel_id` | Announcement channel |
| Profile reminder | `discord_profile_reminder_channel_id` | Announcement channel |
| New-event post | `discord_new_event_channel_id` | Announcement channel, whether or not the pre-day announcement is on |

Each setting shows a permission badge for the destination it would actually use (own channel, fallback or posted message), green only when the bot has every permission that action needs. See [Discord Permission Badges](events/discord-permissions.md).

The signup destination receives a regular message in a text or announcement channel, or an event-titled post in a forum channel.

The start mention has no channel: it replies to the signup post. Existing events and series have the three new fields blank, so they keep posting where they did before. An optional picker shows *Use announcement channel (#name)* while it is blank, has a clear button to go back to blank, and warns when neither it nor the announcement channel is set. The announcement channel picker sits in the pre-day announcement card while that post is on; otherwise it is shown at the end of the channel posts whenever a post with no channel of its own would fall back to it.

The Discord section of the event, series and organization defaults forms is split into three groups:

- **Server event**: the Discord scheduled event, its title and description, signup syncing and marking signups as interested.
- **Channel posts**: the signup post, start mention, pre-day announcement, attendance reminder, profile reminder and (series only) new-event post. Every post except the start mention has its own channel picker.
- **Direct messages**: the signup reminder DM to series subscribers. Single events show "Direct messages are set on recurring series." instead; in the organization defaults it is the default for new series.

Each message toggle has a **Preview** button that shows exactly what Discord will receive for the values in the form, without sending or saving anything. See [Discord Message Preview](events/discord-message-preview.md).

**Discord signup pipeline** (Dota events): clicking *Sign Up* either signs the user up directly (profile complete) or opens a modal with rank-status select → position select view → optional medal+star follow-up → optional screenshot upload. Each step routes through `events.signups.input.apply_signup_input` — the **same service the web `/signup/` endpoint uses** — so the two paths converge on identical writes. Deadlock signups take a separate Discord-only branch that writes `PlayerDeadlockProfile.rank` directly.

#### Signup post delivery

Signup posts use the selected channel's type: ordinary text and announcement channels receive a normal message; forum channels receive a new forum post. The per-post channel choices and announcement-channel defaults above still apply.

When Discord confirms a failed automatic attempt, retries wait 1, 2, 4 and 8 minutes after successive failures, stopping after 5 attempts in total. Changing the channel does not reset this limit or trigger a retry by itself. After fixing the configuration, use **Repost** in the event's **Discord Tasks** panel to start a fresh attempt budget.

Repost requires confirmation and is refused while a signup post attempt is in progress. **Queue repost** queues work; a queued response does not mean the post has appeared in Discord. A queue failure means the work was not accepted, not that Discord rejected a post.

!!! warning "An earlier post may already exist"
    If an earlier attempt's result is unknown, automatic posting stops to avoid duplicates. Check the destination in Discord before explicitly reposting: an earlier post may already exist, and Repost can create a second post. This warning also applies when no successful post has been recorded yet.

A failed announcement notice does not cause the signup post to be posted again. If the current signup post is deleted in Discord, it is eligible for automatic recreation when the deletion is detected; a deletion for an older, replaced post does not clear its replacement.

### RSVP & Signups

Players RSVP from the event page (web) or via the Discord signup post. The signup flow respects event configuration:

- **Auto-approve** — signups go directly to Approved status
- **Manual approval** — admin reviews and approves each signup
- **Waitlist** — when max players is reached, new signups are waitlisted. A signup's waitlist position is its rank among the waitlisted signups in line order, and promotion takes the next waitlisted signup in line
- **Re-RSVP** — cancelled, declined and rejected signups can sign up again. The same signup is reused, so its history stays in one place
- **Sign Up/Maybe switch** — switching between **Sign Up** (commitment `main`) and **Maybe** (`maybe`) changes the same signup. Moving from Sign Up to Maybe frees the seat for the next waitlisted signup
- **Spot transfer** — when the event allows it, a member can give their place in line to another eligible member, or swap places with a member who already holds one. See [Spot transfer](#spot-transfer)

Web and Discord signups share one admission decision. A refused signup lists every unmet rule with a next step, and the event's **ineligible signup handling** decides whether approval rules hold a signup for staff (default) or refuse it: see [Signup Admission and Refusals](events/signup-admission.md).

On events that need a Friend ID, a self-serve signup on the web or Discord also checks the member's stored Friend ID with Steam: see [Checking stored IDs at signup](steam-friend-id.md#checking-stored-ids-at-signup).

Each signup keeps a place in line and its original sign-up, and the signup ledger records every change to it, with who made it and how: see [Signup Ledger & Line Position](events/signup-ledger.md).

The **Signup Line** settings decide whether a returning or switching signup keeps its place in line. They sit on the event's approval tab, on the series' event tab and in the organization's New Event Defaults, and a series passes them on to its future events:

| Setting | Default | When on | When off |
|---|---|---|---|
| **Withdrawing gives up your place** (`line_withdraw_forfeits`) | on | A member who withdraws, declines or is rejected and signs up again goes to the back of the line | They get their old place back |
| **Switching Main/Maybe gives up your place** (`line_switch_restamps`) | on | Moving between Main and Maybe sends the signup to the back of the line | It keeps its place |
| **Allow spot transfer** (`allow_spot_transfer`) | off | Members can give their place to another eligible member, or swap with one who holds a place. See [Spot transfer](#spot-transfer) | The action is hidden and the API refuses it |

The event page lists signups on the **Roster** tab, a board of each roster's Sign Ups,
Waitlist and Priority tracks plus the Awaiting roster and Outside skill range panels: see
[Roster board](events/rosters.md#roster-board). It replaces the old Signups and Waitlist
tabs, whose links redirect to it. The **Maybe** tab shows only when Maybe RSVPs are kept
separate (`maybe_placement=separate`), and the **Removed** tab lists cancelled, declined
and rejected signups.

With both on, which is the default, the order is the same as before these settings existed. Signup rows on the event page and the roll call page show **in line since**: the time the signup took its current place.

#### Staff reasons

The **Staff reasons** setting (`staff_reason_policy`) decides when staff must say why they changed someone's signup. It sits next to the Signup Line settings, and a series passes it on to its future events like the other event settings. Past events keep the setting they had.

| Choice | Value | A reason is required for |
|---|---|---|
| **Optional** (default) | `optional` | nothing; staff can still give one |
| **Required for placements** | `placements` | placements only |
| **Required for every staff change** | `all_staff_changes` | every staff change to a signup |

Placements are the changes that decide who gets a seat: adding a member, approving a waitlisted signup, demoting to the waitlist and reinstating. Approving a pending signup, rejecting, confirming, unconfirming and removing are not placements.

No reason is ever needed for:

- a member changing their own signup, staff included;
- system changes such as waitlist promotions, series cascades and scheduled tasks;
- Discord buttons and commands, which are all member actions on the member's own signup. No staff Discord action exists. One added later would be refused under a strict policy until it collects a reason;
- event-level transitions: starting roll call, reopening signups, starting the tournament, cancelling, restarting and closing;
- ready check open, escalate and close. These apply the ready check rules to everyone at once, so no single member's change needs justifying. To remove one member with a reason, use Remove;
- voice presence and ready check resolve, which already require their own reason.

A reason that is given is saved with the change under every choice. Staff see it in the signup's **History**. Reasons are not shown to members, are not sent in live updates or Discord posts, and are not written to logs.

Under **Optional** the one-click buttons stay one-click. The actions that already open a dialog (the MMR approval recap, Remove, and the roll call confirm, reject and remove dialogs) get an optional reason field. When the choice requires a reason, a one-click action opens a short reason dialog first, and the dialog-based actions mark their field as required.

**API:** each staff signup action (`admin-signup`, `approve`, `demote`, `reinstate`, `void-withdrawal`, `reject`, `confirm`, `unconfirm`, `cancel_signup` and `ready-check/confirm`) accepts an optional `reason` in the body, at most 500 characters after trimming. When the event's choice requires one and none is sent, the endpoint returns 400 `{"error": "reason_required"}`. Status errors come first: a request on a signup in the wrong state gets the usual status error, not `reason_required`. `ready-check/recheck` writes no history, so it ignores `reason`.

#### Voiding a withdrawal

Staff can void a withdrawal that should never have happened: a cancel, a decline or a rejection. The member comes back exactly as they were before it:

- the same status, so a Maybe comes back as a Maybe and a waitlisted member comes back waitlisted;
- the same commitment (main or maybe) and RSVP class;
- the same place in line (`line_seq` and `signed_up_at`).

**Void withdrawal** sits next to **Restore** on cancelled and rejected rows, in the event page's Removed tab and on the [roll call page](events/roll-call.md#3-roll-call-page). It works while signups are open and during roll call. Only event staff can void; members get 403. Voiding counts as a placement under [Staff reasons](#staff-reasons).

Only the signup's latest cancel, decline or rejection can be voided, and only while nothing else has changed the signup since. A signup with no recorded withdrawal, such as one from before the [signup ledger](events/signup-ledger.md) existed, cannot be voided: staff get "This withdrawal has no recorded place to restore." and can still use Restore.

Voiding never moves anyone else. Members promoted into the freed seat keep it. A restored waitlisted member takes their old place in the waitlist and is promoted straight away if a seat is free. When the restored status holds a seat and the event is full, the organization's [Staff placement](organization-settings.md#staff-placement) policy decides, through the `over_capacity` rule:

| Policy | Voiding on a full event |
|---|---|
| **Silent** (default) | Seats the member over capacity and records `over_capacity` as an overridden rule |
| **Confirm** | Asks staff to confirm the warning, with a reason, then seats the member over capacity |
| **Block** | Refuses the void |

When several warnings arrive at once, for example after voiding two rows quickly, they wait in turn and each names its member.

**Restore** treats a recorded withdrawal differently by event state:

- while signups are open, it restores the recorded line place, RSVP class and commitment where capacity permits, but checks current requirements and approval settings again. A member who no longer qualifies becomes pending instead of inheriting their old approval. History records `reinstated`, linked to the original withdrawal;
- while signups are open and the event is full, a member whose restored status would hold a seat goes to the back of the waitlist, whatever the Staff placement policy;
- during roll call, it delegates to the exact historical void when there is room. If the restored status would hold a seat on a full event, Restore is refused: "Event is at capacity; use Void withdrawal to restore this member over capacity."

Rows with no recorded withdrawal keep their existing reinstate behavior. The capacity guard above applies to history-backed restores; Restore never asks to override it. Explicit Void withdrawal is the over-capacity action and keeps its exact historical undo behavior.

The **Void withdrawal** button shows only on rows the void would accept: staff see it when the event is open for signups or in roll call and the row's latest withdrawal is on record with nothing changed since. The signup list carries this as `can_void_withdrawal`, which is always `false` for anyone who is not event staff.

While signups are open, Restore refuses a rejected signup ("Only cancelled signups can be reinstated."). To undo a rejection then, use Void withdrawal.

A void does not undo everything the withdrawal did:

- tournament team membership, captaincy and deputy roles are not restored. The member rejoins the tournament roster when their restored status puts them on it; staff put them back on a team by hand;
- a [late cancel](organization-conduct.md#late-cancels) recorded by the member's own withdrawal stays until the event completes. As for a member who signs up again, completion clears it while the member is still on the event. Staff can also change it in the Attendance panel.

The signup's History shows the void as **Withdrawal voided**, with the reason and any overridden rule. See [Signup Ledger](events/signup-ledger.md#what-gets-recorded).

#### Spot transfer

With **Allow spot transfer** on, a member who holds a place can hand it to another member. Members can only do this while **self sign-ups** are allowed; with them off the button is hidden and the API refuses with `user_signups_disabled`, but staff can still transfer. It is off by default, and a series passes it on to its future events like the other Signup Line settings. Transfers work while signups are open and during roll call, but not while the ready check is held.

- **Give my place** on the member's own signup card opens a dialog that searches only the event organization's members (the [member search](../api/endpoints.md#user-search)); when the organization keeps its member list private the dialog searches all site users instead, and a non-member pick is refused as below. When the chosen member has no place, the transfer takes effect at once: they take the giver's exact place in line (`line_seq` and `signed_up_at`) and status, and the giver's signup is cancelled.
- When the chosen member already holds a place, the two **swap** places. A member can only swap with someone whose place is behind theirs and whose status is not ahead of theirs, so a swap never moves the other member forward against their interest. Main and Maybe places can't be swapped with each other.
- Nobody else moves and nobody is promoted, so the number of seats taken stays the same. Tournament membership follows the new statuses.
- In a swap, each side keeps their own commitment (Main or Maybe); the two are always the same, since Main and Maybe can't swap. In a plain transfer the recipient takes the place's commitment, because a Maybe place is always a Maybe signup: a Maybe place makes the recipient Maybe, a Main place makes them Main.
- Each side keeps their own RSVP class and their own original sign-up (a new signup starts with the default class).
- A giver who later signs up again goes to the back of the line.

**Who the place can go to.** The recipient must be a member of the event's organization and must meet every signup requirement of the event, checked as if they signed up with the giver's commitment. A refusal lists the unmet requirements in the same shape as a signup's eligibility reasons (code, severity, rule, message, fix, params), minus the params that describe the recipient's own profile (their MMR and rank type). A recipient who is not an organization member, or is held by the organization's conduct rules, shows only "Not eligible for this event", so a member can't use the dialog to find out who belongs to the organization or who has a poor attendance record. Members never get an override. On an event with manual approval the recipient still needs staff approval ("Staff will need to approve them."), and a member transfer never gives the recipient a status their own signup would not get. During roll call, a recipient is confirmed only if they confirmed in the ready check themselves; otherwise they take the place as approved and are asked in the live ready check.

**Staff.** Event staff can transfer anyone's place from the **Transfer place** button on the signup rows. A staff transfer is a placement under [Staff reasons](#staff-reasons), so the event's choice may require a reason. Unmet requirements, and a recipient who is not an organization member, go through the organization's [Staff placement](organization-settings.md#staff-placement) policy, the same as other staff overrides. Staff can also place a rejected or dropped member and swap in any direction. During roll call, a member the ready check dropped who gets a place this way is kept by staff in the ready check, as with a reinstate. Staff acting on their own signup are treated as a member.

The roll call page has no transfer button yet; use the event page.

Both signups' History show the change as **Transferred out** / **Transferred in**, or **Swapped** on both sides. See [Signup Ledger](events/signup-ledger.md#spot-transfer).

#### Web vs Discord parity

Both signup paths funnel through `apply_signup_input` and write the same per-org `PlayerDotaProfile` row, so the two surfaces are interchangeable for Dota events. The table below shows where each field is captured and which model it lands on.

| Field | Web (`/signup/`) | Discord modal | Storage |
|---|---|---|---|
| `steam_account_id` (Friend ID) | ✓ when `require_steam_id` | ✓ modal text input, hidden once the player has one | `CustomUser.steam_account_id`, filled only when empty (Dota and Deadlock). The web form shows a stored ID read-only. |
| `positions` (Dota) | ✓ priority dict 0–5 per role (PositionForm) | ✓ slot-ordered list (1st / 2nd / 3rd choice selects) | `PlayerDotaProfile.pos_1..5` booleans (derived) **and** `CustomUser.positions` PositionsModel (priorities 1–5). Web sends a literal dict; Discord's `list[int]` is mapped to priorities by slot index (1st pick → priority 1, 2nd → 2, capped at 5; earliest slot wins on duplicate role). |
| `rank_status` (Dota) | ✓ RankStatusRadioGroup | ✓ rank select | `PlayerDotaProfile.rank_status` |
| `rank_medal` (Dota) | ✓ medal+star → joined ("Legend 4") | ✓ MedalSelect + StarSelect follow-up | `PlayerDotaProfile.rank_medal` |
| `battle_cup_tier` (Dota) | ✓ when `rank_status="never"` | ✓ BattleCupTierSelect | `PlayerDotaProfile.battle_cup_tier` |
| `rank_screenshot` (Dota) | ✓ URL field, validated for `.png/.jpg/.jpeg/.webp` | ✓ Discord attachment URL | `PlayerDotaProfile.rank_screenshot`. Required only when `rank_status="active"` and the event sets `discord_require_rank_screenshot`. "I had an MMR" (previous) records the rank via medal+star without a screenshot. |
| `battlecup_screenshot` (Dota) | ✓ | ✓ | `PlayerDotaProfile.battlecup_screenshot` |
| `deadlock_rank` | **not yet** | ✓ modal text | `PlayerDeadlockProfile.rank` |
| `mmr` numeric (admin-only) | ✓ on approve (`mmr_override`) | ✓ on approve | The org MMR of the **event's game** ([Org MMR per game](org-mmr.md)). `has_active_dota_mmr` and `dota_mmr_last_verified` are set only for Dota events. Also emits an `OrgLog` `set_mmr` entry with `game_type` |

The endpoint is a single canonical action accepting `{intent, profile}`; the older `/rsvp/` and `/tentative/` actions have been removed.

#### Approve flow

Admin approve uses `POST /api/events/signups/{id}/approve/` with optional `{ "mmr": <int> }`. On approve:

- `EventSignup.status` → `approved`.
- If `mmr` is supplied, the org MMR of the event's game is written and the OrgLog records `set_mmr` with `game_type`. The signup ledger's `approved` entry also records the override as `mmr_override` and `game_type` in its after snapshot. An `OrgUser` row is created if missing. The value is checked against that game's range (0–20000); an out-of-range value returns 400.
- The Dota verification flags (`has_active_dota_mmr`, `dota_mmr_last_verified`) are set only when the event is Dota 2.
- The approval dialog suggests a value only for Dota events (`suggested_mmr`). For Deadlock signups `suggested_mmr_range` is `null` with source `"none"`, and `suggested_mmr` is the member's existing Deadlock org MMR or `null`; the dialog shows the self-reported Deadlock rank instead and the input is required.
- **Approve does NOT mutate positions.** The legacy behavior that flattened `pos_N` booleans into `priority=1` on `CustomUser.positions` at approve time has been removed — priorities now come exclusively from the signup write via `apply_signup_input`, which is authoritative. The per-org `PlayerDotaProfile.pos_N` booleans are the derived binary view for that event.

### Repeater Subscriptions

Members subscribe to a series on the series page, from a series event's page, or with *Notify Me for Future Events* on a series event's signup post in Discord. None of these depend on *Post new events*; only the mail icon on the series cards in the organization's series list is shown just while *Post new events* is on. Two distinct notifications hang off a series, and they reach different audiences:

| When | What is sent | Gated by |
|---|---|---|
| An event is created from the series | A **channel embed** announcing the new event | `EventRepeater.discord_notify_new_events` (shown as *Post new events*); posted in `discord_new_event_channel_id`, or the announcement channel when blank; independent of the pre-day announcement toggle |
| `discord_signup_reminder_hours` before the event | A **DM to each series subscriber** who hasn't signed up yet | `discord_signup_reminder` (series only); sent only while signups are open and the event has a Discord scheduled event |

Subscribers without a linked Discord account get no DM, and a cancelled signup counts as not signed up.

Subscribing is what earns you the pre-event signup-reminder DM. The new-event announcement is a channel post, not a DM, and it is silently skipped when neither its own channel nor the announcement channel is set.

---

## End Time, Completion and Staff

These work for every organization; none of them are locked features.

### End time

`Event.ends_at` is an optional end time for a single event, next to `scheduled_at` on
the create and edit forms (testid `event-end-datetime-input`). It must not be before the
start. Blank means a single-session event. It is separate from the series end date
(`EventRepeater.ends_at`, the create form's `ends_at` field), and events generated by a
series leave it blank.

When set, the Discord scheduled event the bot creates ends at `ends_at`; otherwise it
ends three hours after the start.

### Completing an event

Org owners and admins (`has_org_admin_access`) see **Complete** on an event in
`roll_call` or `in_progress`. It moves the event to `completed` through
`events.completion.close_event`, which:

1. moves the state with a conditional update, so a Complete press and the cleanup job
   racing on the same event close it once; the loser gets `closed: false`;
2. writes host and helper ledger entries and sets `contributions_awarded_at`;
3. finalizes the event's attendance outcomes and sets `conduct_finalized_at` (see
   [Attendance outcomes](#attendance-outcomes));
4. invalidates the cached event after commit.

The event payload carries `user_can_manage_event_staff`, which gates the Complete button
and the staff editor. `state`, `host`, `helpers` and `contributions_awarded_at` are
read-only on `EventSerializer`: state changes go only through the action endpoints.

### Automatic close

The hourly `cleanup_stale_events` task closes events one day after they end
(`coalesce(ends_at, scheduled_at) + 1 day`, so a multi-day event is no longer closed a
day after it starts). It calls `POST /api/internal/events/{id}/auto-close/`:

| State | Becomes | Host/helper points |
|---|---|---|
| `roll_call`, `in_progress` | `completed` | awarded |
| `upcoming`, `signups_open` | `cancelled` | awarded if a host or helper is assigned |

The admin's manual **Cancel**, the generic internal `/transition/` endpoint and
`cleanup_stale_repeater_events` never award points.

### Attendance outcomes

Events in an organization with [Conduct](organization-conduct.md) record an attendance
outcome for each expected member. The event lifecycle drives them:

| Action | Attendance outcomes |
|---|---|
| **Complete** or auto-close to `completed` | Finalized: members without an outcome become `attended` (default), except roll-call members who never confirmed, who stay pending for staff. Sets `conduct_finalized_at`. |
| **Cancel** or auto-close to `cancelled` | Voided, late cancels included. The event is read-only for conduct. Sets `conduct_finalized_at`. |
| **Reopen** | Clears `conduct_finalized_at`. Staff edits and late cancels are kept and unfinalized; default and automatic outcomes are deleted and worked out again at the next completion. The `reopen_event` log entry records `attendance_reopened`. |
| **Delete** | Unfinalized outcomes are deleted; finalized ones are voided and kept in member history as "Removed". |

Finalize and void each run once per event, inside the close's transaction, so a
Complete press racing the cleanup job does not double-process. They run whether or not
Conduct is unlocked; while it is locked they only finalize or void outcomes that already
exist. `conduct_finalized_at` is read-only on `EventSerializer`. The generic internal
`/transition/` endpoint skips these hooks; stale-repeater maintenance uses shared
cancellation and runs them.

A member's own cancel within the org's late-cancel window (or after the start) before
the event closes is recorded as a late cancel or no-show; staff actions never are.

### Host and helpers

Org owners and admins assign one host and any number of helpers from the event page.
Anyone can be assigned (their `OrgUser` is created if missing), and one person cannot
be both. The event payload carries their identity only (pk, name, avatar), never
points.

Once an event is `completed` or has `contributions_awarded_at` set, changing its host or
helpers updates the ledger immediately, and so does changing its name, `scheduled_at` or
`ends_at`. Points and the ledger are covered in
[Organization Locked Features](organization-locked-features.md#contributions).

---

## Roll Call

See [Roll Call](events/roll-call.md) for the dedicated roll call feature documentation.
Members outside every roster's skill range are left off the roll call page; staff seat
them from the roster board first.

---

## API Endpoints

### Events

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/events/` | List events (filterable by org, state). `stale_before=<ISO 8601>` keeps events whose `coalesce(ends_at, scheduled_at)` is earlier; `400` if it doesn't parse. |
| GET | `/api/events/managed/` | Active events the signed-in viewer may manage through an organization or league role, at most 5; `has_more` says whether there are others. Never cached. See [My events on the home page](#my-events-on-the-home-page). |
| POST | `/api/events/` | Create event (org staff only) |
| GET | `/api/events/{id}/` | Event detail |
| POST | `/api/events/{id}/signup/` | Canonical signup. Body: `{"intent": "rsvp" \| "tentative", "profile": {...SignupInputPatch}}`. Replaces the deleted `/rsvp/` and `/tentative/` actions. |
| POST | `/api/events/{id}/admin-signup/` | Staff signs another user up (e.g. via Discord interaction or manual add); overridden eligibility rules return the staff override `409`, see [Staff placement](events/signup-admission.md#staff-placement) |
| POST | `/api/events/{id}/open_signups/` | Transition to signups_open |
| POST | `/api/events/{id}/start_roll_call/` | Transition to roll_call |
| POST | `/api/events/{id}/start_tournament/` | Start tournament with the confirmed roster |
| POST | `/api/events/{id}/cancel/` | Cancel while retaining signup statuses and writing cancellation history. Optional `{"reason": "text"}` accepts strings up to 2,000 characters; omitted/blank is allowed, null/non-string/oversized input is `400`. Removes the linked tournament and live Discord scheduled event, clears `scheduled_event_id` and voids attendance outcomes. |
| DELETE | `/api/events/{id}/` | Org staff: delete an empty-history event, or receive `409` with the ledger-entry count. Only org admins may explicitly confirm with `?confirm=true`; existing history survives. |
| POST | `/api/events/{id}/complete/` | Complete the event from `roll_call` or `in_progress`, award host/helper points and finalize attendance outcomes (org admin). Returns the event; `400` from any other state or when another close won the race. |
| PUT | `/api/events/{id}/staff/` | Set host and helpers (org admin). Body: `{"host_id": <int\|null>, "helper_ids": [<int>, ...]}`. Returns the event. `400` if the host is also a helper or a user doesn't exist. Writes an `OrgLog` `set_event_staff` entry. |
| GET | `/api/events/{id}/discord-logs/` | Discord notification audit log for the event's tournament |
| GET | `/api/events/{id}/permission-checks/` | Read-only Discord permission checks for the saved event's destinations (event staff). `?refresh=true` rechecks. See [Discord Permission Badges](events/discord-permissions.md). |
| POST | `/api/events/{id}/permission-checks/` | Permission checks for unsaved edits to this event (event staff). Body: `{"checks": [...], "refresh": <bool>}`. |
| GET | `/api/events/{id}/lobby-password/` | The event's lobby password. Org staff get `{mode, password, source, can_manage}`, registered players (approved or confirmed signup, or rostered) get `{password}`, anyone else `404`. Never cached. |
| POST | `/api/events/{id}/lobby-password/regenerate/` | New random lobby password (org staff); `409` in fixed mode. Existing lobbies keep theirs. |

### Signup actions (admin)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/events/signups/{id}/approve/` | Approve a signup. Optional body `{"mmr": <int>}` writes the org MMR of the event's game and logs `set_mmr`. Does NOT mutate positions. |
| POST | `/api/events/signups/{id}/reject/` | Reject a signup |
| POST | `/api/events/signups/{id}/confirm/` | Confirm attendance (roll-call) |
| POST | `/api/events/signups/{id}/unconfirm/` | Reverse a confirm |
| POST | `/api/events/signups/{id}/demote/` | Move an active signup to the waitlist; it moves to the back of the line. Nobody is promoted into the freed seat; staff fill it by hand |
| POST | `/api/events/signups/{id}/cancel_signup/` | Cancel a signup (user or admin) |
| POST | `/api/events/signups/{id}/reinstate/` | Re-enable a cancelled signup. Staff restore the exact place when the withdrawal is on record and that would not seat the member over capacity; otherwise the member goes to the waitlist while signups are open, and roll call answers 400. See [Voiding a withdrawal](#voiding-a-withdrawal) |
| POST | `/api/events/signups/{id}/void-withdrawal/` | Void the latest cancel, decline or rejection and restore the signup exactly (event staff; `403` for anyone else). Optional body `{"reason": "...", "acknowledged_codes": ["over_capacity"]}`. `400` when the signup is not cancelled or rejected, or has no recorded withdrawal; `409` `override_required` on a full event under the Confirm or Block policy. See [Voiding a withdrawal](#voiding-a-withdrawal) |
| POST | `/api/events/signups/{id}/transfer/` | Give this signup's place to another member, or swap when they hold one. Body `{"recipient_user_id": <int>}`; staff on someone else's signup may add `reason` and `acknowledged_codes`. Returns `{mode: "transfer" \| "swap", correlation_id, giver, recipient}`. Refusals are 400 `{code, error, reasons?}` with `code` one of `transfer_disabled`, `event_state`, `ready_check_held`, `giver_not_active`, `user_signups_disabled` (members only), `same_user`, `recipient_not_found`, `recipient_removed`, `commitment_mismatch`, `swap_would_demote_recipient`, `gate_distance`, `recipient_ineligible`; `reasons` uses the eligibility reason shape. A non-member recipient is `recipient_ineligible` for members; staff get it as the `not_org_member` override. `409` `override_required` for staff. `403` for anyone other than the signup's member or event staff. See [Spot transfer](#spot-transfer) |

### Repeaters & defaults

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/events/repeaters/` | List repeaters |
| POST | `/api/events/repeaters/{id}/subscribe/` | Subscribe to repeater |
| POST | `/api/events/repeaters/{id}/unsubscribe/` | Unsubscribe |
| POST | `/api/events/repeaters/{id}/create-event/` | Create an extra ("one-off") event attached to the series (org staff). Body: `{"scheduled_at": <ISO8601>, "open_signups": <bool>, ...config overrides}`. Returns `201` with the event; `409` on an occurrence collision, `400` on a past/out-of-range time or an invalid override, `403` for non-staff. |
| GET | `/api/events/repeaters/{id}/lobby-password/` | The series' lobby password mode and fixed password (org staff; `404` for anyone else). |
| POST | `/api/events/repeaters/{id}/reactivate/` | Reactivate a paused series and realign its upcoming events (org staff). Returns `200` with `{"detail", "created_count", "is_active"}`. |
| GET | `/api/events/defaults/` | Get org event defaults |
| PATCH | `/api/events/defaults/{id}/` | Update org defaults |
| GET | `/api/discord/organizations/{id}/channels/` | List Discord channels |
| POST | `/api/discord/organizations/{id}/permission-checks/` | Read-only Discord permission checks for draft creation, series and defaults settings (org staff). Body: `{"checks": [...], "refresh": <bool>}`. |
