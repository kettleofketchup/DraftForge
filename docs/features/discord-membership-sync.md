# Live Discord Membership Sync

Live membership sync keeps an organization's member list aligned with its linked
Discord server. It is **off by default** and is separate from nickname syncing or
outbound Discord server-role management. Membership sync reads who belongs to the
server; it does not assign Discord roles or kick anyone from Discord.

## Enable or disable sync

An organization owner or admin can open **Org Settings → Discord** on the
organization page. Site administrators can also administer this setting.

1. Link a Discord server and save the server selection first.
2. Turn on **Live membership sync**.
3. Read and accept the confirmation. The initial repair imports **all human server
   members**, not just people who already have a DraftForge profile. It can also
   remove existing Discord-linked organization members who are absent from the server.

The bot must belong to the server and have member access. An operator must enable
Discord's privileged **Server Members Intent**; see the
[operator runbook](../development/discord-membership-sync.md).

The toggle has its own confirmation and applies immediately, independently of the
settings modal's shared save bar. Save a changed server before enabling sync or
requesting a repair. If another admin changes the configuration concurrently, reload
its current state before trying again.

To stop automation, turn the toggle off and confirm. **Disabling does not restore
removed memberships or revoked roles.** Clearing the linked server also disables
sync. Changing to another server invalidates old work and schedules repair against
the newly saved server; review that server's membership before switching.

## Who is added or removed?

- Human members are added on initial repair or when they join. Bots are excluded.
- Discord-backed profiles are created when needed, without creating a password,
  authenticated session or login authorization. Existing Discord identities are
  reused; matching usernames alone do not merge accounts or claim an existing profile.
- Leaving, being kicked or being banned can deactivate the person's organization
  membership after a fresh Discord check confirms absence.
- The **organization owner and organization admins are protected** at the time of
  each change. They are not removed, even if absent from the server.
- Organization staff and promoters are **not protected**. Site-wide staff or admin
  status alone does not protect an organization membership. Global privileges are
  not revoked by membership sync.
- Profiles **without a linked Discord identity are unchanged**. They are not treated
  as absent and are not automatically matched to someone by name.

Changes are asynchronous, not instantaneous. Live events trigger fresh checks;
initial, reconnect and periodic repairs recover missed events. Routine repair is
scheduled about every 15 minutes, with jitter and bounded retries.

## What departure preserves, and what rejoining restores

Removal means a retained, inactive organization membership, not deletion of the user
account. The person disappears from the current member list and member count and
loses membership-dependent access and eligibility. Their organization nickname is
cleared. MMR and game profiles, contributions, attendance, teams, tournaments and
event history are retained.

| Assignment | On confirmed departure | On confirmed rejoin |
|---|---|---|
| Organization staff or promoter | Revoked | Not automatically restored; an admin must grant it again |
| League admin/staff and event host/helper | Retained but dormant for scoped access | Existing assignments become effective again with active membership |
| Organization owner/admin | Protected; membership remains active | No departure to undo |

Rejoining reactivates the same membership and refreshes its Discord nickname. It does
not recreate historical rows or automatically re-grant revoked staff/promoter roles.
Assignments and privileges in other organizations are unaffected.

## Manual membership and role changes

With sync **disabled**, manual membership management continues to work, including
explicitly re-adding an inactive member. Disabling alone does not reactivate anyone.

With sync **enabled**, manually re-adding an inactive Discord-linked profile requests
a fresh member check rather than immediately overriding Discord. Wait for the check
to confirm that the person is present. A new manual member can still be added, but a
Discord-linked person absent from the server can subsequently be deactivated by repair.
No-Discord profiles remain manually managed.

CSV imports, tournament signup and other implicit member-creation paths do not
reactivate a departed membership. New staff, promoter, league or event-operator grants
to inactive members are rejected. For a Discord-linked person without a membership
while sync is enabled, scoped grants may require a member check before retrying.
Owner transfers and organization-admin grants are protected operations that ensure
active membership.

## Health and repair

The Discord settings panel shows health, the last repair summary and **Reconcile now**.
A manual repair queues work; it does not synchronously call Discord. It has its own
**60-second cooldown**, independent of the automatic repair schedule, and is unavailable
while repair is pending or syncing. Settings refresh about every five seconds.

| State | Meaning |
|---|---|
| `disabled` | Automation is off. |
| `pending` | Initial or requested repair is waiting for processing. |
| `syncing` | Repair is in progress. |
| `healthy` | A recent repair succeeded and the live source is available. |
| `degraded` | Sync needs retry or its source/worker is stale. |
| `blocked` | Bot authentication, member intent or server access needs attention. |

The panel groups degraded and blocked health under a paused message. Do not interpret
an old successful timestamp as proof that the current source is healthy. An incomplete
repair is labelled separately and can include valid changes already committed before
the interruption. Repair summaries report added, rejoined, removed and protected
members; the API also includes unchanged unlinked profiles and failures.

### Reason codes and next steps

These diagnostic codes are available in sync status and operator logs; the panel
uses a common paused message rather than displaying every code.

| Reason | Action |
|---|---|
| `bot_unavailable` | Ask an operator to check bot authentication and availability. |
| `members_intent_required` | Ask an operator to enable Server Members Intent and reconnect the bot. |
| `missing_access` | Check that the bot belongs to the linked server and can access its members. |
| `rate_limited` | Allow the bounded retry/backoff to run; avoid repeated manual repairs. |
| `fetch_failed` | Retry after the network or Discord API recovers. |
| `invalid_roster` | Ask an operator to investigate a malformed or inconsistent response. |
| `repair_incomplete` | A repair hit a budget, or live updates were missed and a repair is due. Inspect partial results and operator budgets before retrying. |
| `source_stale` | Ask an operator to check the bot gateway connection and heartbeats. |
| `worker_stale` | Ask an operator to check Celery beat, the worker and internal API connectivity. |

!!! warning "Unavailable is not absent"
    A failed, incomplete, cached or rate-limited roster never authorizes removal.
    Bot removal, lost access and server unavailability pause destructive work rather
    than removing everyone. Even after a complete roster, a missing person needs a
    fresh, authoritative absence check before deactivation.

For deployment, diagnostics and rollback, see the
[operator runbook](../development/discord-membership-sync.md).
