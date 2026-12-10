# Notification Message Types

Every member message DraftForge sends is listed in one place:
`backend/notifications/registry.py`. The frontend never hard-codes message types. It
reads them from `frontend/app/lib/notifications/messageTypes.generated.ts`, which is
generated from the registry, so a new message type appears as an opt-out option
without a frontend change.

!!! note
    The registry is the catalogue. Org policy, member preferences and the delivery
    record sit on top of it; see [Policy, preferences and deliveries](#policy-preferences-and-deliveries).
    Sending through them is later work (epic #486).

## Concepts

| Name | What it is |
|---|---|
| `MessageGroup` | A set of related messages that members opt out of together (`roster_changes`, `pre_game_reminders`, ...). `opt_outable_default` says whether members may opt out when the org has no policy. |
| `MessageType` | One message: `key`, `group`, `label`, `description`, `audience`, `channels`, `essential_default`, `essential_locked`, `urgent`. |
| `Channel` | Where it can be delivered: `dm`, `ephemeral` (an interaction reply) or `channel_post`. |
| `Audience` | Who receives it: `signup`, `subscriber`, `tournament_participant`, `match_player`. |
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
`roster_changes`, `pre_game_reminders` and `series_updates`, and the essential messages
are the types with `essential_default`.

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
| `duplicate` | none | a send for `<dedupe_scope>:<user id>` was already planned; the item carries that row's id and status |
| `suppressed_opt_out` | `suppressed_opt_out` | the member opted out of a non-essential, opt-outable type |
| `skipped_no_discord` | `skipped_no_discord` | a `dm` and the member has no linked Discord account |
| `send` | `pending` | otherwise |

Only a `send` row holds its dedupe key. A member who was opted out or had no Discord
account when a message was planned still gets it from a later plan with the same
`dedupe_scope` once that has changed.

`record_results` applies send outcomes in one batch. It moves `pending` rows to `sent`,
`failed`, `skipped_test` or `ephemeral_fallback`, `failed` rows to `ephemeral_fallback`,
and `suppressed_opt_out` rows to `ephemeral_opted_out`. Any other change is skipped and logged as
`delivery_result_ignored`.

`undeliverable_members(event_id)` returns the members whose latest attempted DM for the
event (`sent`, `failed`, `ephemeral_fallback` or `skipped_no_discord`) did not arrive.

Logs use `system="notifications"`, `subsystem="policy"`: `deliveries_planned` (counts per
outcome), `plan_unknown_recipients`, `delivery_result_ignored`, `policy_updated`.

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
