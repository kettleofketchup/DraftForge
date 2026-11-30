# Discord Server Management

DraftForge can sync an organization's admin and staff roster to two Discord roles,
give those roles permissions inside selected categories, and create voice channels
for teams. Open **Org Settings → Discord → Server management** to configure it.
The organization enables this feature; individuals do not opt in or switch powers on.

## Install and verify the server

One bot has two install tiers:

| Tier | Requested permissions |
|---|---|
| **Base** | The existing bot installation permissions for event integration. |
| **Server management** | Base plus View Channel, Connect, Speak, Move Members, Mute Members, Deafen Members, Manage Channels and Manage Roles. |

An org owner or org admin chooses **Grant server management**, approves the same bot
in Discord and returns to settings. Re-authorizing upgrades the existing installation;
there is no second bot. The return shows **Server management granted** and opens this
section. That toast confirms the install flow, not that every requested permission was
granted: Discord lets the approver untick permissions, so check the diagnostics too.

The callback verifies the server using Discord's authorization-code exchange. Typing
a server ID into organization settings does **not** verify it or enable management.
An `exchange_failed` error means verification failed; retry the install, or ask an
operator to check that the bot and OAuth credentials belong to the same application.
No additional client-secret setting is required for this release.

## Set up and enable

The setup checklist tracks the verified server, bot permissions, DF Admin role,
DF Staff role and at least one managed category. Configure these while management
is disabled, then switch it on. Missing permissions and hierarchy problems remain
visible in the diagnostics; never assume an install approval granted all permissions.
Use **Grant server management** to repair missing server permissions.

Only the **org owner and org admins on the org roster** can change this configuration.
Org staff can open this section read-only once management is enabled or revoking.
Site administrators retain read access but gain no Discord-management write access
merely by being site administrators. While management is enabled or revoking, admin-team
changes and ownership transfer also require a roster org admin or owner; a site-admin
shortcut cannot confer Discord powers.

### Create or adopt the roles

The defaults are **DF Admin** and **DF Staff**; both names are configurable. Create
new roles or choose existing guild roles. Both must carry **zero server-wide
permissions** and be ordinary roles, not roles managed by an integration.

- The org owner and org admins receive DF Admin only.
- Org staff receive DF Staff.
- Recipients must be active guild members with a Discord login linked to their
  DraftForge account, matching its Discord ID. A manually entered ID alone is not enough.
- Discord roles never grant access on the website. Sync is DraftForge → Discord only.

!!! warning "Adoption makes DraftForge authoritative"
    Sync removes the adopted role from anyone outside the eligible DraftForge roster,
    even if they already held it in Discord. Review the member-count confirmation before
    adopting. A role with server-wide permissions needs explicit **Adopt and clear
    server-wide permissions** confirmation. DF-role overrides outside managed targets
    are also removed during reconcile; do not reuse a role that must retain unrelated powers.

Adopting existing roles requires the acting admin to have matching authority in Discord,
not just permission on the website. DraftForge refuses unsafe role shapes and hierarchy.
In **Discord Server Settings → Roles**, drag the bot's highest role **above both DF roles**.
Administrator on the bot does not remove the role-hierarchy requirement.

> Screenshot placeholder: Server Settings → Roles, showing the bot role above DF Admin and DF Staff.

Roster changes queue a sync, and a periodic reconcile runs every **30 minutes**.
**Sync now** requests a run sooner (limited to one request per org per 30 seconds).
Sync status shows the last result and blockers; partial or failed is not completion.

## Categories and permission toggles

Choose up to **five** existing categories or create new ones. New team channels inherit
the category's privacy: DraftForge does not make a private category public or rewrite
`@everyone` and unrelated-role overrides.

Adopting an existing category requires matching Discord-side authority and confirmation.
Private children the adopter cannot manage are excluded and left alone. The category's
**authorized mask** limits which permission bits DraftForge may apply there. Bits the
adopter could not grant are not applied. An org admin with the necessary Discord access
can explicitly include an excluded child later.

DraftForge applies its two roles' overrides to the **category and each included child**.
Editing a category's overrides in Discord does not propagate them to existing children.
Reconcile picks up new children within 30 minutes, or sooner with **Sync now**;
DF-created team channels receive overrides immediately. DF owns only the two roles'
overrides; other roles' and individual members' overrides are preserved.

| Permission | DF Admin default | DF Staff default |
|---|---|---|
| View Channel | On | On |
| Connect | On | On |
| Speak | On | On |
| Move Members | On | On |
| Mute Members | On | On |
| Deafen Members | On | On |
| Manage Channels | On | Off |
| Manage Permissions (Discord's Manage Roles bit on a channel) | On | Off |
| Send Messages | Off | Off |
| Read Message History | Off | Off |

These toggles govern **category-scoped** powers, not guild-wide role permissions.
Giving a staff role Move Members here does not grant it in unrelated categories.
Actual effective access still depends on Discord's other roles and overrides.

### Manage Permissions and channel creation

For a non-Administrator bot, granting **Manage Permissions** to DF Admin requires an
explicit Manage Permissions allow for the bot's own role on the category **and every
included child**. The diagnostic `manage_permissions_requires_overwrite` lists the
places needing it; a guild-level Manage Roles grant alone does not satisfy this check.

Team channels are created with a parent category and no explicit overwrite payload,
so Discord inherits the category's existing overwrites, including the default DF Admin
Manage Permissions allow. The creation check accepts that bit when the bot has an
explicit category allow and the corresponding guild permission. It still blocks other
inherited bits the bot does not hold; unrelated overwrites are never stripped to bypass
this check. Administrator is not required.

!!! warning "Do not blindly use Discord's Sync Permissions"
    Sync Permissions replaces a child's own overrides with its category's. That can
    discard private-channel exceptions or unrelated overrides. Configure the required
    bot allow explicitly on the affected channels instead; DraftForge preserves unrelated
    overrides when applying its own roles.

## Team voice channels

Roster staff use the **Teams** tab on a tournament, or the **Discord** tab on an event,
to choose a managed category and **Create team channels**. Events linked to a tournament
use that tournament's teams and owning organization; standalone events use their event teams.
There is an option to create a lobby when the category has none, and an org admin can
select an existing voice channel as the category's lobby in settings.

DraftForge creates one channel per team, named after the team. Names are truncated and
deduplicated rather than taking over a pre-existing channel with the same name. The
voice limit comes from `people_per_team` (tournament or event), defaults to **5** when
missing, and is clamped to **1–99** (including zero or negative values). A created lobby is unlimited.
Only DF-recorded channels are renamed or deleted by team-channel jobs; pre-existing
team voice channels and an existing lobby are not taken over or deleted.

If a worker stops before persisting a new channel's ID, DraftForge reports
`ownership_unverified` instead of adopting a same-name channel. Cleanup marks the
unresolved claim abandoned without binding or deleting any candidate. A server
administrator must inspect Discord and the operation report to resolve the orphan
manually; names and creation timestamps are not proof of ownership.

### Move players and return to lobby

**Move to teams** moves each linked team member who is already in voice **inside one
of the organization's active managed categories** to their team channel. A member in an
unmanaged category or a voice channel outside any category is **outside category**
and is skipped. Members not in voice or not in the server are also skipped and reported.
The action never pulls people in from unrelated channels or connects disconnected users.
Excluded private children are also outside this boundary, even when the bot can see them.
Both source and destination must currently be voice channels in the authorized categories;
a team channel or lobby relocated from its configured category is skipped. The same
exclusion boundary applies when cleanup clears server mute/deafen.

**Return to lobby** moves eligible players back to the configured lobby. It is disabled
until a lobby is configured. Jobs report per-member outcomes; queued or running jobs
keep action buttons disabled, including when another staff member started the job.

!!! warning "Server mute and deafen persist"
    Discord's server mute/deafen state belongs to the member, not the channel. A mute
    applied inside the managed category can persist after the member leaves it. Return
    to lobby and team-channel removal attempt to clear server mute/deafen for affected
    players still in managed voice. Discord cannot clear these flags through this operation
    when the member is no longer in voice, and failures may need manual Discord moderation.

### Removal and automatic cleanup

**Remove team channels** requests cleanup of DF-created channels. A channel with anyone
in it, including another bot, is **never deleted**. Occupancy must be fresh; missing gateway information delays
removal rather than assuming the channel is empty.

Automatic cleanup runs hourly after the recorded deadline:

- Events: six hours after `ends_at`, or `scheduled_at` if no end is set; at creation the
  deadline is at least two hours ahead. Closing or cancelling caps it at two hours after
  close. Reopening recomputes the deadline with that two-hour minimum.
- Tournaments: six hours after reaching `past`; otherwise a fallback of 24 hours after
  the later of now and `date_played`. No automatic deletion while `in_progress`.
- Deleting an owner marks its DF-created channels due for cleanup.

The panel shows the current cleanup time. Occupied or unavailable channels are retried;
after **12** failed deletion attempts a record is marked **abandoned** and requires
manual removal in Discord once empty. These are deadlines, not guaranteed deletion times.

## Disable, reset or switch servers

**Disable** stops new management work and enters **revoking** until synced-role holders
have been removed. It keeps configuration and category overrides so it can be enabled
again. **Reset**, changing servers, deleting the organization and replacing a role queue
durable revocations against the old guild and role. Reset and server changes clear the
binding and setup; run Grant server management again before configuring a new server.

Revocation removes holders and DF-role overrides; DF-created roles can be deleted,
whereas adopted roles are not deleted. Reset, guild changes and org deletion also mark
DF-created voice channels for cleanup. Occupied channels still wait. Cleanup and
revocation keep retrying when the old server cannot be reached. If the bot has left,
re-add it with the required permissions, or have a server administrator remove the
old role memberships and overrides manually; an inaccessible server is not reported
as successfully cleaned up.

## Not in this release

Powers are statically scoped to categories. Presence-gated powers (only while staff sit
in a particular voice channel) are not supported. Holding a DF role never grants website
permissions. There is no per-user on-duty switch and no second management bot.

## Related documentation

- [Organization Settings](organization-settings.md)
- [Discord Permission Badges](events/discord-permissions.md)
- [Server management API](../api/endpoints.md#discord-server-management)
