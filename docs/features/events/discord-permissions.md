# Discord Permission Badges

Permission badges show whether the bot has the effective permissions needed for a particular action at its actual destination. They appear in event, series and organization-default Discord settings, and in an event's **Discord State** and task rows. Hover or focus a badge for missing permissions, current granted permissions, blockers, destination and observation time. Click or tap to keep the details open; click the badge again, press Escape or click outside to dismiss.

!!! note "Read-only diagnostics"
    Checking permissions and using **Recheck** only read Discord information. They do not send messages, create scheduled events or fire tasks. A verified check **does not guarantee delivery**: Discord outages, resource changes and execution-time errors can still prevent an action. Diagnostics do not block saving configuration. Saving and firing tasks retain their existing behavior and may send messages.

## Badge meanings

Only a current `verified` result is green. History labels such as **Posted** describe past activity, not current permissions; **Bot connected** describes membership, not access to every channel.

| Status | Meaning |
|---|---|
| `verified` | All action-specific effective permission requirements are satisfied and the required resource evidence is available. |
| `missing_permissions` | One or more required permissions are missing, or a known permission blocker applies. Details list the missing flags and alternatives. |
| `unconfigured` | No server, no destination, or no saved reference exists yet. This is not verification. |
| `unknown` | Discord could not supply complete, current evidence. It is not proof that permissions are absent. |
| `unsupported` | The current sender, channel type or Discord endpoint cannot support verification of this operation. Granting more permissions does not fix it. |
| `not_applicable` | The action is recipient-dependent, such as a direct message, rather than a guild/channel permission check. |

**Checking**, **Not checked**, disabled options and **Check expired** are neutral, never green. Expired details may retain historical grants, explicitly labeled as historical rather than current.

## Which destination is checked?

- **Configured**: the channel selected for this action in the current form or saved settings.
- **Fallback**: the channel the sender uses when an own channel is blank. Attendance reminders, profile reminders and new-event notices use the announcement channel even when announcements are disabled. Signup fallback is eligible only when announcements are enabled and their channel is configured.
- **Posted**: the channel or thread of an existing stored message. Changing the channel setting does not move the old post; its edit badge still checks the old destination and verifies the bot authored the message.
- **Prospective**: requirements for an operation whose actual resource does not exist yet, such as a start mention before the signup post. It cannot be verified until that reference exists.
- **Guild**: scheduled-event operations check server-level permissions, not the announcement channel.
- **Recipient**: DM delivery depends on the recipient and cannot be established by server permission bits.

### One badge per channel

Each channel picker shows a compact Discord status badge with an Info icon directly underneath. It covers **only enabled settings that send to that channel**. If several pickers select the same channel, each of them shows that channel's badge, with the same status and details, so you see the permissions where you choose the channel. A picker left blank shows the badge of the channel it falls back to. All pickers share one check per channel, so repeating the badge sends no extra requests. Options without their own channel, such as **Mention signed-up members before start**, retain their status beside the option. Discord State retains its separate per-action rows.

- **Signup channel** checks the primary **Post event signup embed** destination. A missing permission in a different announcement channel cannot make this badge red.
- **Announcement channel** combines **Pre-day announcement**, **Post new events** and any other enabled setting that uses this channel. The signup fallback check appears here, not under a different signup channel. A per-post channel left blank also contributes here; details say it has no channel of its own and uses the announcement channel.
- An explicit attendance, profile or new-event channel checks only uses of that destination. Clearing it moves its check to the announcement channel's badge immediately, without saving.

A channel badge such as **2 settings blocked** tells you how many enabled settings cannot send there. Its details start with **Blocked**, **Working** and **Unable to verify**, naming each affected setting before showing the required/missing permissions. For example: **Pre-day announcement won't post here — missing Embed Links.** Unknown, expired, unsupported and unchecked uses are not described as working or known blocked. A setting with multiple checks is counted once, with each use listed separately.

Disabled settings do not affect a channel's status; a channel with no enabled uses is neutral. Green means **every enabled use of that channel** has a current, verified result. A verified use cannot hide another use that is missing, unknown, expired or unsupported. Details keep a fixed header and scroll within the available viewport, including on small screens.

!!! note "Blocked does not change your settings"
    A blocked setting means Discord currently prevents that use. It does **not** switch the option off or disable saving. You can retain your intended configuration, fix the channel permissions and recheck.

Unsaved form edits are checked against the draft settings. Creation forms, series and organization defaults use organization previews; an existing event uses event-scoped previews. Discord State checks saved settings and historical references even when no Discord history exists yet.

## Minimum permissions by action

These are effective permissions after the bot's roles, channel overwrites and implicit restrictions have been applied. Role order does not override channel denies. Thread actions use their parent's overwrites. Server ownership and an existing server-wide bypass are recognized, but are not a recommended remedy.

| Action | Destination and minimum requirement |
|---|---|
| `signup_create` | Text/announcement channel or forum parent: **View Channel**, **Send Messages**, **Embed Links**. Uses a regular message in text/announcement channels and a post in a forum. Does not require Create Public Threads. A forum requiring an unsupplied tag remains blocked. |
| `signup_fallback` | Text/announcement channel: **View Channel**, **Send Messages**, **Embed Links**. Separate from the primary signup post. |
| `announcement` | Text/announcement channel: **View Channel**, **Send Messages**, **Embed Links**. Announcement role pings apply only when a primary signup post is configured, since only then is the notice linking to it sent. Without one, the announcement badge checks the role-free signup message the announcement channel receives instead. |
| `attendance_reminder` | Own or fallback text/announcement channel: **View Channel**, **Send Messages**, **Embed Links**. |
| `profile_reminder` | Own or fallback text/announcement channel: **View Channel**, **Send Messages**, **Embed Links**. |
| `new_event_notice` | Series own or fallback text/announcement channel: **View Channel**, **Send Messages**, **Embed Links**. |
| `start_mention` | Posted signup destination: **View Channel**, **Read Message History**, and **Send Messages** (or **Send Messages in Threads** for a thread). The reply is plain text, so Embed Links is not required. Pending until the signup reference exists. |
| `signup_edit`, `announcement_edit` | Posted text/announcement channel or thread: **View Channel**, a verified existing message authored by the bot, and an accessible, active, unlocked destination. Does not require Manage Messages for the bot's own edit. |
| `scheduled_event_create` | Server: **Create Events**. Manage Events alone does not satisfy creation. |
| `scheduled_event_update`, `scheduled_event_delete` | Verified saved scheduled event: **Create Events OR Manage Events** for the bot's own event; **Manage Events** for another creator. If creator identity is unknown, Create Events alone cannot produce green. No saved reference means pending. |
| `mark_interested` | Unsupported: the current operation uses an undocumented endpoint. No permission grant can make it verified. |
| `signup_reminder_dm`, `tournament_dm` | Recipient dependent: never green based on server permissions. Includes draft and hero-draft link DMs. |
| `template_post` | Reusable checker profile for text/announcement embeds: **View Channel**, **Send Messages**, **Embed Links**. RSVP reactions additionally need **Read Message History** and **Add Reactions**. |
| `admin_channel_post` | Internal checker profile: text/announcement **View Channel**, **Send Messages**, **Embed Links**. Not exposed by public previews. |

### Install authorization and permission evidence

The management install tier's owner/admin restriction applies to generating its
DraftForge link, not to Discord's external consent screen. A successful callback means
that Discord identified the installed server, not that every requested permission was
accepted. Its message is **Server management authorization completed; check permissions**.
Use fresh effective-permission diagnostics before assuming the bot can perform an action;
unsigned callback permission parameters are not evidence. See
[bot OAuth prerequisites](../../api/endpoints.md#bot-oauth-configuration-prerequisite).

### Internal management permission profiles

These profiles support permission and hierarchy detection. They are not accepted by
organization previews or event endpoints; use the dedicated server-management
`checks/` endpoint for saved or draft settings.

| Profile | Requirements |
|---|---|
| `server_manage_roles` | Guild **Manage Roles**. Selected roles must be below the bot's top role, have no server-wide permissions and not be integration-managed. |
| `server_manage_channels` | Guild **Manage Channels**. |
| `server_move_members` | Guild **Move Members**. |
| `category_manage` | **View Channel**, **Manage Channels**, **Manage Roles / Permissions**, plus any additional requested permission bits. |
| `voice_channel_manage` | The category profile plus **Connect**, on voice or stage channels. |

Administrator does not bypass role hierarchy. Equal-position roles rank the lower
snowflake above the higher one. A bot that owns the server bypasses hierarchy; missing bot-role metadata
never establishes authority. Channel checks still require channel access, including
Connect on voice channels. When an internal check explicitly requests Manage Roles in
its additional permissions, a non-Administrator bot needs an explicit allow overwrite
on the channel for one of its roles or its member ID.

Management diagnostics can report `role_above_bot`, `role_managed_by_integration`,
`role_has_permissions`, `role_has_overwrites`, `bot_cannot_edit_channel`,
`manage_permissions_requires_overwrite` and `category_overwrites_exceed_bot`.
Blockers may include `role_name`, `bot_role_name`, `channels` and missing permission
labels. Hierarchy remediation names the roles to move in **Server Settings → Roles**.
Some blockers describe evidence supplied by internal callers, not scans performed by
the generic permission evaluator. These profiles do not synchronize or change Discord.

### Role mentions

For signup and announcement payloads that ping configured roles, a role already marked mentionable needs no extra mention permission. For a non-mentionable role, either make that role mentionable (the narrower remedy) or allow **Mention Everyone**. A deleted configured role must be replaced. Fallback signup messages do not inherit role-ping requirements they do not use.

### Threads and timeouts

Archived or locked threads stay unverified even when permission bits are present. Private-thread access requires confirmed bot membership; missing or unreadable membership evidence is not treated as access. No automatic unarchive or unlock is assumed.

An active communication timeout restricts the effective set to already-granted **View Channel** and **Read Message History**, including for server-event checks. Details distinguish current grants from pre-timeout grants; pre-timeout grants do not satisfy an action now.

## Freshness and Recheck

Successful snapshots are cached for at most **60 seconds**; errors for at most **10 seconds**. Each result uses its oldest dependency's observation time and earliest expiry. Checks refresh while viewed and on window focus; green expires when the evidence expires. External role or overwrite changes may therefore take time to appear.

**Recheck** requests fresh observations for the batch. Refresh is limited to **5 requests per minute per viewer**, with at most one upstream refresh per server per 10 seconds. Concurrent refreshes can share an observation without extending its age; throttled results disclose that state. Discord rate limits expose a retry delay rather than sleeping or testing by sending. A failed refresh replaces an earlier success with an unknown result, not stale green.

Checks are bounded to 20 actions and 25 role IDs per action, with a 15-second overall read budget and at most 5 seconds per read. Missing credentials, unavailable resources or budget exhaustion cannot verify an action.

## Details and troubleshooting codes

Details expose required permissions (including alternatives), missing flags, all known effective grants, destination, blockers and observation times. Unknown grants are not represented as an empty permission set. Raw permission bitfields and Discord IDs use decimal strings to avoid numeric precision loss.

| Reason | What to do |
|---|---|
| `no_server_configured` | Choose a Discord server. |
| `no_channel_configured` | Choose a destination, or configure an eligible fallback. |
| `bot_unavailable` | Check the bot's server membership and connection. |
| `credential_unavailable` | Ask a site operator to check bot credentials. |
| `forbidden_read` | Discord denied a required read; check the bot's access to the resource. |
| `resource_unavailable` | Check that the destination or saved resource still exists in this server. |
| `rate_limited` | Wait for the indicated retry delay before rechecking. |
| `network_error` | Discord could not be reached or the read budget expired; recheck when available. |
| `malformed_snapshot` | Discord information was incomplete or invalid; verification must wait for complete evidence. |
| `pending_signup_post` | Wait for the signup post to exist before checking its actual reply destination. |
| `unsupported_channel_type` | Choose a channel type supported by this action. |
| `unsupported_endpoint` | The operation has no supported endpoint in the current integration. |

| Blocker | Meaning |
|---|---|
| `missing_reference` | A saved message/event reference is needed. |
| `forum_requires_tag` | The forum requires a tag the current sender does not supply. |
| `communication_timeout` | The bot is timed out; pre-timeout grants do not apply now. |
| `role_not_mentionable` | Make the role mentionable or allow the required mention permission. |
| `role_missing` | Replace a configured role that no longer exists. |
| `thread_archived` | The posted thread is archived. |
| `thread_locked` | The posted thread is locked. |
| `private_thread_access` | Bot membership/access could not be confirmed. |

## Staff access and API

Organization previews require organization staff access. Saved event checks and event previews require event staff access, which can include staff of the event's league without organization-wide access. Permissions are authorized before any snapshot/cache lookup. A supplied channel from another server exposes no channel metadata. Checks do not broaden access to Discord history.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/discord/organizations/{id}/permission-checks/` | Organization-scoped draft checks for event creation, series and defaults. |
| GET | `/api/events/{id}/permission-checks/` | Server-derived saved event checks; `?refresh=true` requests a refresh. |
| POST | `/api/events/{id}/permission-checks/` | Draft checks for an existing event; only server-held references establish ownership. |

POST requests contain `checks` and optional `refresh`; each check has a unique key, action, optional channel ID and role IDs, and optional RSVP flag. Clients cannot assert a guild, message ownership or scheduled-event ownership. Diagnostic errors never prevent a configuration save.


## Backend roster synchronization lifecycle

Server management has backend persistence, a role-sync worker and a settings API
([endpoints](../../api/endpoints.md#discord-server-management-settings)). Configuration
is disabled by default. There is no settings UI yet; the registered Django admin pages
are read-only. Organization roster owners and admins use the API to:

- create dedicated roles or adopt existing ones, and rename them;
- create or adopt up to five categories and include excluded child channels;
- choose the permissions each role gets in managed categories;
- preview checks for a draft before saving, then enable, disable, sync now or reset.

Organization staff can read the config and run checks. Adopting a role or category
needs the caller's linked Discord account to hold that authority in the live server,
so DraftForge never grants more than the person handing it over could. Adopted
categories record only the permission bits the caller held; widening permissions
later extends that mask only for categories where the caller has the authority.
Adoption reads the server live rather than from the shared permission snapshot cache,
and only trusts a Discord account proven by Discord login. Private child channels created
in or moved into a managed category later are not managed until someone with authority
over that channel includes it; public children inherit the category settings.
Cancelling this org's own pending revocation of a role, by adopting it again, takes
the org's sync lease, so it cannot race a running revocation.

Installing the management tier records a verified guild and actor but never enables
sync by itself. The optional dedicated bot OAuth secret and matching-application
credential checks described in the API guide still apply.

When enabled, the worker reconciles roster role assignments and selected category
permission overwrites. It respects bot hierarchy, configured permission masks and
excluded channels. It never grants server-wide Administrator permissions. A created
role's unexpected server-wide bits are cleared before adding holders; an adopted
role with such bits is blocked instead of changed. Read failures do not become
empty desired rosters.

Admin/staff membership changes, ownership changes, account relinks, deactivation,
deletion and account merges request reconciliation after the database transaction
commits. While enabled or revoking, admin-team writes require an organization
roster admin or owner; site-admin status alone cannot add privileged roster members.
Organization responses include `discord_management_state` for consumers.

A role can be bound to only one management slot across all organizations. The
database rejects reuse in the same slot or both slots of one org; validation rejects
cross-slot reuse, and sync plans refuse any conflicting configuration written outside
model validation. If removing an unwanted holder from a role fails, or a fresh member
read shows an unwanted holder on an adopted role, that role gets no new members or
permission-expanding overwrites in that run. Other roles continue.

Changing or clearing the configured server invalidates management verification and
disables it. A successful base-tier install can switch servers, but management-tier
upgrades remain locked to the configured server. Only a current roster admin/owner
can verify management, including when reauthorizing through the base tier.

Server switches, resets, organization deletion and install-time guild switches
dispatch their revocation tasks after commit; the beat sweep remains the recovery
path. Switch/reset and organization deletion preserve detached revocation records so old
roles can be cleaned up even after the organization disappears. Revocation removes
holders and overwrites, deletes only roles created by the application, and records
blocked or incomplete work for retry. A zero-holder count alone does not hide an
overwrite-removal failure. Managed-channel records are reserved for later channel
capabilities; this slice adds no channel creation, occupancy, movement or cleanup
endpoints or schedules.

See the [internal sync API](../../api/endpoints.md#internal-discord-role-sync).
