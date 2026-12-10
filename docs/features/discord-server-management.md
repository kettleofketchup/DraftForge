# Discord Server Management

DraftForge can sync an organization's admin and staff roster to two Discord roles,
give those roles permissions inside selected categories. Open **Org Settings → Discord → Server management** to configure it.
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

Roster changes queue a sync, and a periodic reconcile runs every **30 minutes**.
**Sync now** requests a run sooner (limited to one request per org per 30 seconds).
Sync status shows the last result and blockers; partial or failed is not completion.

## Categories and permission toggles

Choose up to **five** existing categories or create new ones. DraftForge does not make
a private category public or rewrite
`@everyone` and unrelated-role overrides.

Adopting an existing category requires matching Discord-side authority and confirmation.
All private children stay excluded until explicitly included, even when the adopter
has authority over them. Other children the adopter cannot manage are also excluded. The category's
**authorized mask** limits which permission bits DraftForge may apply there. Bits the
adopter could not grant are not applied. An org admin with the necessary Discord access
can include an excluded private child later with **Include**; the confirmation names
the channel and says DraftForge will then replace DF-role overrides there.

DraftForge applies its two roles' overrides to the **category and each included child**.
Editing a category's overrides in Discord does not propagate them to existing children.
Reconcile picks up new children within 30 minutes, or sooner with **Sync now**;
DF owns only the two roles'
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

### Manage Permissions

For a non-Administrator bot, granting **Manage Permissions** to DF Admin requires an
explicit Manage Permissions allow for the bot's own role on the category **and every
included child**. The diagnostic `manage_permissions_requires_overwrite` lists the
places needing it; a guild-level Manage Roles grant alone does not satisfy this check.

!!! warning "Do not blindly use Discord's Sync Permissions"
    Sync Permissions replaces a child's own overrides with its category's. That can
    discard private-channel exceptions or unrelated overrides. Configure the required
    bot allow explicitly on the affected channels instead; DraftForge preserves unrelated
    overrides when applying its own roles.

## Disable, reset or switch servers

**Disable** stops new management work and enters **revoking** until synced-role holders
have been removed. It keeps configuration and category overrides so it can be enabled
again. **Reset**, changing servers, deleting the organization and replacing a role queue
durable revocations against the old guild and role. Reset and server changes clear the
binding and setup; run Grant server management again before configuring a new server.

Revocation removes holders and DF-role overrides; DF-created roles can be deleted,
whereas adopted roles are not deleted. Revocation keeps retrying when the old server cannot be reached. If the bot has left,
re-add it with the required permissions, or have a server administrator remove the
old role memberships and overrides manually; an inaccessible server is not reported
as successfully cleaned up.

## Settings states

The section shows a loading placeholder until the configuration arrives and a readable
error if the API refuses or fails. Viewers who cannot change it see a read-only notice;
controls are disabled and write actions such as **Sync now** are hidden. The server
decides whether the viewer can manage it, so a site administrator who is not the org
owner or a roster admin stays read-only. **Recheck** refreshes live diagnostics without
changing Discord. A stale server binding, a revoking state and a partial or failed sync
are shown as alerts or status text, not as completion.

## Team voice channels

Open a tournament's **Teams** tab or an event's **Discord** tab to manage its team
voice channels. The panel is separate from organization settings. It appears only
when the server says the viewer can manage channels: org roster staff with access to
that tournament or event. Website administrator status or league staff status alone
does not grant this capability. Event Discord logs still require event staff access;
a channel manager does not gain access to those logs or to event administration.

- **Create team channels** uses the chosen managed category, the team names and the
  configured team size. When that category has no lobby, **Also create a lobby channel**
  optionally creates one. Otherwise an org admin can pick an existing lobby in
  **Server management**. Existing unrelated channels and roles are left alone.
- **Move players to team channels** affects rostered players with a verified Discord
  link who are already in voice. Private channels require explicit approval in
  settings; excluded channels and channels outside managed categories are not used.
- **Return to lobby** moves eligible players back to the configured lobby. It is
  unavailable until there is a lobby. A failed unmute is reported separately from a
  successful move, so staff can unmute that player in Discord.
- **Remove team channels** asks for confirmation and removes only DraftForge-created
  channels. Occupied channels, including channels occupied by bots, are kept and
  retried later. An in-progress tournament keeps its channels; otherwise the panel
  shows the next automatic cleanup deadline. An abandoned removal needs manual
  attention in Discord.

Actions are manual. Accepting an action only queues it; the panel polls the job and
shows progress, success, partial completion or failure. The per-player report shows
moved and skipped players, with reasons such as no verified link, not in voice,
outside the category or missing bot permissions. The channel report lists each
creation/removal outcome. Server rejections (including an action already running,
a changed configuration or a missing lobby) are shown rather than treated as success.
A status read failure offers **Retry status**; check the report before repeating an
action.

## Not in this release

Powers are statically scoped to categories. Presence-gated powers (only while staff sit
in a particular voice channel) are not supported. Holding a DF role never grants website
permissions. Team voice channels and member moves are on tournament and event pages, not in these settings. There is no per-user on-duty switch and no second management bot.

## Related documentation

- [Organization Settings](organization-settings.md)
- [Discord Permission Badges](events/discord-permissions.md)
- [Server management API](../api/endpoints.md#discord-server-management-settings)
