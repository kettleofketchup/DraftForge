# Notification Message Types

Every member message DraftForge sends is listed in one place:
`backend/notifications/registry.py`. The frontend never hard-codes message types. It
reads them from `frontend/app/lib/notifications/messageTypes.generated.ts`, which is
generated from the registry, so a new message type appears as an opt-out option
without a frontend change.

!!! note
    The registry is the catalogue. Org policy, member preferences and the delivery
    record sit on top of it; see [Policy, preferences and deliveries](#policy-preferences-and-deliveries).
    Sending goes through [`send_member_message`](#sending-member-messages).

## Concepts

| Name | What it is |
|---|---|
| `MessageGroup` | A set of related messages that members opt out of together (`roster_changes`, `pre_game_reminders`, ...). `opt_outable_default` says whether members may opt out when the org has no policy. |
| `MessageType` | One message: `key`, `group`, `label`, `description`, `audience`, `channels`, `essential_default`, `essential_locked`, `urgent`. |
| `Channel` | Where it can be delivered: `dm`, `ephemeral` (an interaction reply) or `channel_post`. |
| `Audience` | Who receives it: `signup`, `subscriber`, `tournament_participant`, `match_player`, `season_member`. |
| Essential | Delivered even when the member opted out. Orgs can change the essential set, except for `essential_locked` types. |
| `conduct` group | Reserved and locked: every type in it must be `essential_locked`. |

The registry is a set of frozen pydantic models with no Django imports, so the exporter
runs with `python -I`. Its field constraints and validators are also the source of the
frontend's Zod schemas; see [Pydantic to Zod](pydantic-zod.md).

## Adding a message type

1. Add a member to `MessageKey` in `backend/notifications/registry.py`. Keys are
   `area.name` in lower snake case, for example `rsvp.promotion`.
2. Add a `MessageType` entry to `MESSAGE_TYPES` (and a `MessageGroup` to `GROUPS` if you
   need a new group, plus a `GroupKey` member). The order of `MESSAGE_TYPES` must match
   `MessageKey`.
3. Regenerate the frontend file and commit it with the registry change:

    ```bash
    just py::gen-message-types
    ```

4. Run the registry tests:

    ```bash
    just test::run 'python manage.py test notifications.tests -v 2'
    ```

Building `REGISTRY` (a `MessageRegistry`) at import enforces the rules below, so an
invalid registry fails on import, in the exporter and in the tests.

| Rule | Enforced by | Reaches Zod |
|---|---|---|
| label and description not blank, at least one channel | `Field` constraints | yes |
| keys, groups, audiences and channels are known values | the `StrEnum`s | yes |
| no unknown fields | `extra="forbid"` | yes (`.strict()`) |
| no duplicate channels; `essential_locked` implies `essential_default`; a locked group is not opt-outable | model validators on `MessageType` / `MessageGroup` | no |
| keys unique and well formed; every type's group exists; every `conduct` type locked; a `channel_post`-only type is not in an opt-outable group | `registry_errors()`, run by `MessageRegistry` | no |

## The generated file

`messageTypes.generated.ts` holds:

- a Zod schema and inferred type per model and enum: `MessageKeySchema`,
  `GroupKeySchema`, `ChannelSchema`, `AudienceSchema`, `MessageGroupSchema`,
  `MessageTypeSchema`, `MessageRegistrySchema` (enum values via `.options`);
- the catalogue itself: `MESSAGE_REGISTRY`, typed as `MessageRegistry`, with camelCase
  fields (`MESSAGE_REGISTRY.messageTypes`, `MESSAGE_REGISTRY.groups`).

It is formatted with the frontend's Prettier config, and two runs produce identical
bytes. Never edit it by hand.

## CI freshness check

```bash
just py::gen-message-types --check
```

This writes nothing and exits 1, naming the first differing line, when the committed
file differs from what the registry produces. The `unit` job in
`.github/workflows/unit-tests.yml` runs it, so a registry change without a regenerated
file fails CI.

## Policy, preferences and deliveries

The models live in `backend/notifications/models/`; the logic in
`backend/notifications/policy/` (`from notifications.policy import ...`).

| Model | Cached | What it holds |
|---|---|---|
| `OrgNotificationPolicy` | yes | One per org: `opt_out_groups`, `essential_keys`, `group_overrides`, `granularity` (`group` or `type`), `dm_fallback_ephemeral`, `updated_by`. |
| `NotificationPreference` | yes | A member's opt-out for one scope, `group:<group key>` or `type:<message key>`, either global (no org) or for one org. One row per user, org and scope. |
| `MessageDelivery` | no | One row per planned member message: the decision and its outcome. |

### Org policy

With no policy row the registry defaults apply: members may opt out of
`roster_changes`, `pre_game_reminders`, `series_updates` and `season_updates`, and the
essential messages are the types with `essential_default`.

A policy row replaces those defaults. `opt_out_groups` is the complete set of groups
members may opt out of, and `essential_keys` the complete set of essential types. A new
row starts with the registry defaults. The row also snapshots the registry keys it was
saved against, so a group or type added to the registry later gets its registry default
until the org sets that list again; keys removed from the registry are dropped. A list
passed to `update_policy` (or changed in the admin) is taken as complete for the current
registry.

- Types with `essential_locked` (every `conduct` type) are essential whatever the policy
  says, and the `conduct` group can never be opt-outable. `clean()` rejects it.
- `granularity=group` offers members one switch per group; type-scope preferences are
  ignored. `granularity=type` applies both.
- `group_overrides` changes only how a group is shown: `{"<group>": {"label": ..., "description": ...}}`.
- `clean()` validates every group and key against the registry.

Write through `update_policy(org, actor=..., **fields)` and
`set_preference(user, scope, opted_out=..., organization=None)`. Both run `full_clean()`
and invalidate the cached row after commit. They do no permission checks; the API views
do.

### Resolution

`effective_catalog(org)` returns the registry with the org's policy applied: per group
whether it is opt-outable, per type whether it is essential and opt-outable. A type is
opt-outable when its group is, it is not essential, and it is delivered to the member
(`dm` or `ephemeral`; a `channel_post`-only type is never suppressed).

For an opt-outable type the first matching preference wins:

1. org, `type:<key>` (only with `granularity=type`)
2. org, `group:<group>`
3. global, `type:<key>` (only with `granularity=type`)
4. global, `group:<group>`
5. none: opted in

Preferences on scopes that are not opt-outable stay in the database and are ignored.

### Planning

```python
plan = plan_deliveries(
    "rsvp.promotion", user_ids,
    organization_id=org.pk, event_id=event.pk,
    dedupe_scope=f"rsvp.promotion:{event.pk}",
)
for item in plan.to_send:
    ...
record_results([DeliveryResult(item.delivery_id, "sent", dm_id=ledger_row.pk)])
```

`plan_deliveries` decides every recipient in one batch and writes their
`MessageDelivery` rows in one transaction. Its queries do not depend on the number of
recipients (users, policy, preferences, existing dedupe keys, then the insert; SQLite
splits a large insert into batches). Policy and preference reads skip the cache, so a
policy change applies to the next send. Each recipient gets one outcome:

| Outcome | Row written | When |
|---|---|---|
| `duplicate` | none | a send for `<dedupe_scope>:<user id>` was already planned; the item carries that row's id and status, and `decision`: the outcome this plan would give the member now |
| `suppressed_opt_out` | `suppressed_opt_out` | the member opted out of a non-essential, opt-outable type |
| `skipped_no_discord` | `skipped_no_discord` | a `dm` and the member has no linked Discord account |
| `send` | `pending` | otherwise |

Only a `send` row holds its dedupe key. A member who was opted out or had no Discord
account when a message was planned still gets it from a later plan with the same
`dedupe_scope` once that has changed.

The plan also carries the type's effective `essential` flag and the org's
`dm_fallback_ephemeral` setting.

`record_results` applies send outcomes in one batch. It moves `pending` and `failed`
rows to `sent`, `failed`, `skipped_test`, `unknown`, `ephemeral_fallback`,
`suppressed_opt_out` or `skipped_no_discord` (a `failed` row moves again when a
retryable failure is resent, or when the member opted out before the retry), and
`suppressed_opt_out` rows to `ephemeral_opted_out`. Any other change is skipped and
logged as `delivery_result_ignored`. A result's `dm_id` is linked only when that
ledger row exists and no other delivery links it (`delivery_dm_link_skipped`
otherwise). A `failed` result without an error code takes the linked ledger row's
`error_code` and `http_status`.

`undeliverable_members(event_id)` returns the members whose latest attempted DM for the
event (`sent`, `failed`, `ephemeral_fallback` or `skipped_no_discord`) did not arrive.

Logs use `system="notifications"`, `subsystem="policy"`: `deliveries_planned` (counts per
outcome), `plan_unknown_recipients`, `delivery_result_ignored`, `policy_updated`.

## Sending member messages

Celery has no database, so member DMs go through
`notifications.dispatch.send_member_message`. It plans each recipient over the
internal API, sends through the DM ledger (`discordbot.dm.send.send_dm`) and records the
outcome over the internal API. It never opens a DM channel itself.

```python
summary = send_member_message(
    MessageKey.SERIES_SIGNUP_REMINDER,
    [Recipient(sub.user_pk) for sub in subscribers],
    organization_id=event.organization_id,
    event_id=event.pk,
    dedupe_scope=f"series.signup_reminder:{event.pk}",
    render=render,          # (recipient, target) -> MemberDM
    on_outcome=on_outcome,  # optional, after each send
)
summary.delivered, summary.failed_labels(), summary.opted_out, summary.auth_rejected
```

- Recipients are planned in chunks of 100. `render` runs only for recipients that
  are sent, and returns the ledger idempotency key, subject, context and message.
  `target` (`user_id`, `discord_user_id`) is the planned recipient.
- `Recipient` takes a user pk or, when the caller has none, a Discord id; an
  unknown one is reported as `unknown_recipient` and not sent.
- A `duplicate` whose earlier row is `pending` or `failed` is sent again with the same
  idempotency key, and the ledger refuses anything it already delivered. When the
  member opted out or unlinked Discord since, that row is recorded as
  `suppressed_opt_out` or `skipped_no_discord` instead.
- A rejected bot token stops the batch after recording what was sent; unattempted
  rows stay `pending`.
- If the plan call fails, the chunk is not sent (`plan_unavailable`). If the record call
  fails, the rows stay `pending` and `summary.unavailable` counts them, so a lease
  retry resolves them.

| Message key | DM kind | Dedupe scope |
|---|---|---|
| `series.signup_reminder` | `signup_reminder` | `series.signup_reminder:<event>` |
| `event.profile_reminder` | `profile_reminder` | `event.profile_reminder:<event>` |
| `tournament.draft_link` | `tournament_draft_link` | `tournament.draft_link:<tournament>:<task run>` |
| `tournament.herodraft_link` | `tournament_herodraft_link` | `tournament.herodraft_link:<hero draft>:<task run>` |
| `lobby.info` | `lobby_info` | `lobby.info:<game lobby>:<task run>` |
| `season.*` with a DM | `season_notice` | `season_notice:<notice>` |
| `rsvp.signup_receipt`, `rsvp.reachability_check` | `signup_confirmation` | `interaction:<id>`, `reaction:<attempt>` or `web_signup:<attempt>` |

Each scope matches its ledger key, so delivery rows and ledger rows pair one to one.
Signup replies are described under [Signup replies](#signup-replies).

### Outcome mapping

`notifications.delivery_map.delivery_status_for` turns a ledger outcome into the
delivery status to record:

| `DMOutcome.status` | Recorded |
|---|---|
| `sent` | `sent` |
| `failed` | `failed`, with `error_code` and `http_status` (50007 when DMs are closed) |
| `unknown` (the send started and was interrupted) | `unknown` |
| `skipped_test_mode` | `skipped_test` |
| `skipped_no_discord` | `skipped_no_discord` |
| `skipped_disabled` | `failed` (the dispatcher never asks for it) |
| `ledger_unavailable` | nothing: the row stays `pending` and a later plan of the same scope resends it |
| `duplicate` | the ledger row's status, mapped as above, while the delivery is `pending`; nothing for a refused resend of a `failed` delivery |

Signup reminders still write `DiscordEventDM` from the ledger claim hook, so the
"already sent" checks on the event pages are unchanged. Opted-out members get no
claim and no `DiscordEventDM`. Lobby passwords are only in the rendered embed: the
ledger context holds the side, and the dispatcher never writes `payload`.

Tournament and lobby logs keep "Sent X/Y" and the failed usernames, and append
`. Opted out: N` when members opted out. A batch where everyone left opted out
counts as a success.

### Signup replies

Every signup-flow result reply (Sign Up, Maybe, Decline, screenshot upload,
refusals) goes through `notifications.interaction.reply_to_member(interaction, key, *,
event, result, content, embed, view)`; `reply_to_signup`, `reply_signed_up` and
`reply_refused` pick the key and build the content. It defers with
`defer(ephemeral=True, thinking=True)` (the module docstring explains why `thinking=True`
must stay), plans the member over the internal API with
`dedupe_scope="interaction:<interaction id>"`, sends through
`discordbot.dm.gateway.send_interaction_dm` and records the result with `dm_id` set to the
ledger row.

| Plan / send outcome | Member sees | Recorded |
|---|---|---|
| `sent` | DM; the "thinking" placeholder is deleted | `sent` |
| `forbidden` (50007) | ephemeral `<@id>` reply with the content | `ephemeral_fallback`, `error_code=50007` |
| `forbidden`, org `dm_fallback_ephemeral` off | ephemeral `<@id>` notice without the content | `failed`, `error_code=50007` |
| `failed`, `unknown` | ephemeral reply with the content | `failed` / `unknown` with the Discord codes |
| `ledger_unavailable` | ephemeral reply with the content | nothing (the row stays `pending`) |
| plan `suppressed_opt_out` | ephemeral reply with the content, no ledger claim | `ephemeral_opted_out` |
| plan unavailable, unknown member | DM through the ledger; ephemeral reply if that fails | nothing |

Keys:

- `rsvp.reachability_check` (essential) for a `signed_up` reply when the event's ready
  check DMs a Ready button (`SignupEventPresentation.reachability_check`, from
  `events.ready_check_core.effective_mode(event) == "automatic"`). A staff-verified roll
  call never DMs, so it does not count.
- `rsvp.signup_receipt` for everything else, including tentative, decline and refusals.

Both map to `DMKind.SIGNUP_CONFIRMATION`. The gateway bot has no database, so the backend
puts the key flag and the text on the event presentation it returns with each signup
result: `notifications.renderers.rsvp.reachability_check(event)` is the line saying
confirmation is mandatory (when `roll_call_enabled` and `ready_check_notify_on_signup`),
appended to `signed_up` replies. The plan endpoint takes the organization from `event_id`
when the bot sends none.

Reactions have no ephemeral reply. `reply_to_reaction` sends through
`send_member_message` with the same keys and `dedupe_scope="reaction:<attempt id>"`. An opted-out
member still gets a refusal or pending reply, since there is nowhere else to show it, but
no plain receipt (recorded `suppressed_opt_out`). A reactor with no DraftForge account, or
one that could not be planned, is DMed through the ledger with no record. Refused and pending reactions get a reply as before; a successful reaction gets
one only when it is the event's reachability check.

Web signups (`process_rsvp` / `create_tentative_signup` with `SignupMeans.WEB`) queue
`notifications.tasks.send_signup_receipt` after commit. The backend renders the key and
text; the task sends them through `send_member_message` with
`dedupe_scope="web_signup:<attempt id>"` and the ledger key
`signup_confirmation:web:<attempt id>`. A web member who opted out gets no DM; the page
already shows the result.

Error replies sent before there is a signup result (bad input, backend unreachable) stay
plain ephemeral messages outside the choke point.

These records feed `undeliverable_members(event_id)`, which #542 turns into operations
notices. The reply helpers live in `notifications/interaction.py` and
`notifications/signup_replies.py`.

### Season messages

League seasons send the `season.*` types. What each one says to members, and its
defaults, is in [League Seasons](../features/seasons.md#discord-messages).

| Group | Types | Members may opt out |
|---|---|---|
| `season_actions` | `season.team_approved`, `season.team_rejected`, `season.result_review`, `season.reschedule_proposed` | no |
| `season_updates` | `season.reschedule_declined`, `season.match_time_changed`, `season.roster_added`, `season.roster_removed`, `season.match_reminder` | yes |
| `season_posts` | `season.registration_open`, `season.round_posted`, `season.results_posted`, `season.bracket_posted`, `season.champion_posted` | no: `channel_post` only |

All of them have the audience `season_member`. `season.match_reminder` has the channels
`dm` and `channel_post`; the other types in the first two groups are `dm` only.

**Config.** `Season.notifications` and `SeasonTemplate.notifications` hold the same JSON,
a `NotificationConfig` (`seasons/notices/schemas.py`). `seasons/notices/catalog.py` lists
each type's options, placeholders, default and expiry. `resolve_config` reads a stored
config: a missing type gets its default, and anything unreadable is off. The config only
decides whether the season emits a message. The org policy and the member's preferences
still apply when the DM is planned.

**Outbox.** A service calls `emit` or `emit_many` (`seasons/notices/emit.py`) inside the
action's transaction. That inserts a `SeasonNotice` row with a unique `key` and the ids
that identify the fact, never text, and queues `seasons.tasks.deliver_season_notice`
after commit. A failure to insert or queue is logged and never fails the action.

```mermaid
sequenceDiagram
    participant S as Season action
    participant D as SeasonNotice
    participant W as Worker
    participant B as Backend
    S->>D: insert row (same transaction)
    S->>W: queue after commit
    W->>B: plan
    B-->>W: DM part, channel part, or drop
    W->>B: channel-start (just before the post)
    W->>W: post, then send_member_message
    W->>B: finish with the outcomes
```

- `plan` takes a 12-minute lease, reads the season, config and fact again, and drops the
  notice when it expired, was turned off or is no longer true. It also applies the rate
  caps in `seasons/notices/limits.py`. Over the cap on captains' moves it drops the
  channel half and answers `refused` with the reason `held`; the sweep queues the notice
  again once the new time has stood long enough.
- DMs are safe to retry, because the dedupe scope and the ledger key name the notice.
- A channel post goes out at most once. `channel-start` moves the row to `sending`; a
  post that Discord did not confirm becomes `uncertain` and is never retried. A timeout
  of our own rate limiter sends no request, so it is retried like any failure. That is
  `limiter_timeout_fails=True`; other callers of the sender still get `uncertain`.
- Retries wait 2, 10, 30 and 60 minutes; match reminders wait 1, 2 and 4.
- `seasons.tasks.sweep_season_notices` runs every minute. It records the match reminders
  that are due and queues pending notices whose task was lost. When the windows of
  several lead times are open, only the shortest gets a reminder.
- A late reminder's key ends with the moment the match was set or moved, so moving a
  match back to an earlier time reminds again.
- Channel posts go through `discordbot.utils.send_to_configured_channel` with
  `source="season_notice"` and the notice id as `source_id` in `DiscordMessageLog`. With
  `TEST=True` the worker posts nothing.

To add a season message: follow [Adding a message type](#adding-a-message-type), then add
the key to `SeasonMessageKeyLiteral`, `CATALOG`, the checks in `facts.py` and the text in
`render.py`, map it in `notifications/delivery_map.py` if it is a DM, and call `emit`. A
new DM type also needs a migration that keeps it off in running seasons (see
`seasons/migrations/_quiet.py`).

Logs: `season_notice_planned`, `season_notice_finished`, `season_notice_emit_failed` and
`season_notice_enqueue_failed` (`system="seasons"`, `subsystem="notices"`). They carry
ids, the message key, the status and the reason.

### Internal API

Both endpoints need the internal service token (`X-Internal-Token`).

- `POST /api/internal/notifications/plan/`: `message_key`, `channel` (default `dm`),
  1 to 100 `recipients` (`user_id` or `discord_id`), `organization_id`, `event_id`,
  `tournament_id`, `dedupe_scope`. It returns one item per recipient, in order:
  `index`, `user_id`, `outcome`, `delivery_id`, `discord_user_id`,
  `existing_status`, `decision`, plus `essential` and `dm_fallback_ephemeral`.
  Without `organization_id`, the event's organization is used; an `event_id` whose
  event no longer exists is dropped.
- `PATCH /api/internal/notifications/deliveries/`: 1 to 500 `results`
  (`delivery_id`, `status`, `error_code`, `http_status`, `dm_id`). It returns
  `{updated, ignored}`.

The client (`notifications/internal_client.py`) retries a missing or 5xx answer
twice. It retries a plan only when the plan has a dedupe scope, because a retried
plan then sees its first attempt's rows as duplicates.

Logs: `member_message_dispatched` (`system="notifications"`, `subsystem="dispatch"`,
counts per status), `notification_plan_unavailable` and `delivery_record_unavailable`
(`subsystem="internal_client"`), and `notification_plan_rejected`
(`subsystem="internal_api"`).

### The delivery record

`MessageDelivery` snapshots the message key, group, whether it was essential, the
channel and the recipient's Discord id. Its recipient, organization, event and
tournament foreign keys are `SET_NULL`, and each has a `*_ref` integer copy, so the
record survives when the event or org is deleted. A check constraint keeps each
`*_ref` equal to its foreign key while the key is set. `dedupe_key` is unique (nullable).
The optional `dm` link points at the `discordbot.DiscordDM` ledger row that carried the
send. The admin lists all three models.

The populated test database has a "Notification Preset Org" whose policy lets members
opt out of `roster_changes` and `pre_game_reminders`, with the confirm request,
reachability check, escalation nudge and promotion essential, at group granularity
(`tests/populate/notifications.py`).
