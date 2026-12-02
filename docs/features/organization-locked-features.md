# Organization Locked Features

Five locked features can be unlocked per organization: **Promotion** (a dashboard for
inviting organization members and other eligible players to upcoming events over
Discord DMs), **Contributions** (a
points ledger and leaderboard for the people who host, help and promote),
**Conduct** (attendance records, show rates and turnout forecasts; see
[Organization Conduct](organization-conduct.md)), **Leadership** (captain points
and teammate ratings; see [Organization Leadership](organization-leadership.md)) and
**MMR sync API** (app tokens for pushing member MMRs from an external service; see
[MMR sync API](org-mmr-sync-api.md)).
This page is the guide for org owners and admins. The API is listed in
[API Endpoints: Organization locked features](../api/endpoints.md#organization-locked-features),
and the permission rules in [Roles & Permission Matrix](../dev/auth/roles.md#promoter-and-locked-features).

Host and helper assignment, the **Complete** action and the event end time are not
locked: they work for every organization. See [Events](events.md#end-time-completion-and-staff).

---

## Unlocking a feature

Only a site admin (`is_staff` or `is_superuser`) can unlock or lock a feature. There
are two places to do it:

- **Site administration → Locked features** in the organization page sidebar
  (or searchable section drawer on phones), shown only to site admins. It opens a
  dedicated section with a switch and a notes field per feature;
- Django admin, under **Org features**.

Both write through the same service, which records who unlocked the feature, when, and
an `OrgLog` entry (`enable_feature` / `disable_feature`). The notes field is for
payment provenance (for example "paid via PayPal, Nov 2026"); it is never shown to
anyone but site admins. Feature rows are never deleted: locking sets `enabled` off and
keeps the notes.

The switches are independent. Promotion works without Contributions, and Conduct
works without either.

!!! info "Locked means invisible"
While a feature is locked its tabs, buttons and admin sections are hidden, and its
API returns `403` with `{"code": "feature_locked"}`. Nothing is deleted. Unlocking
it again brings back everything, including templates, promoters and the ledger.

!!! note "The ledger is written even while Contributions is locked"
Promo sends and host/helper awards always create ledger entries. When an org
unlocks Contributions later, its earlier history is already there.

---

## Promoters

A **promoter** can use the Promotion dashboard and earn points for it, and nothing
else: promoters cannot edit events, tournaments or organization settings. For a private
member list (`members_private`) they count as plain members.

Owners and admins add and remove promoters in the **Promoters** section of the org's
admin team panel. The section only appears while Promotion is unlocked. Adding someone
creates their org membership if they lack one and writes an `add_promoter` log entry.

Staff, admins and the owner can also use the dashboard; promoter is simply the lowest
role that gets in. If Promotion is locked, promoter membership stays stored but grants
nothing.

---

## Promotion

The **Promotion** tab on the organization page lists upcoming events
(`upcoming` or `signups_open`). Upcoming and signups-open event pages also get a
**Promote** button for anyone with promoter access.

### Message templates

Org staff and above create and edit templates; promoters can only use them. When an
org first unlocks Promotion it gets one starter template, "First invite". A template
body is at most 2000 characters.

Templates use these placeholders, and only these:

| Placeholder             | Fills with                                                                                            |
| ----------------------- | ----------------------------------------------------------------------------------------------------- |
| `{player}`              | The recipient's server nickname, then Discord display name, then Discord username, then site nickname |
| `{promoter}`            | The sender's name                                                                                     |
| `{event}`               | Event name                                                                                            |
| `{event_time}`          | `<t:UNIX:F>`, full start date and time                                                                |
| `{event_time_relative}` | `<t:UNIX:R>`, time until start ("in 3 days")                                                          |
| `{event_date}`          | `<t:UNIX:D>`, start date only                                                                         |
| `{signups_open}`        | `<t:UNIX:R>` for when sign-ups open, empty if not set                                                 |
| `{event_link}`          | Full URL of the event page                                                                            |
| `{org}`                 | Organization name                                                                                     |
| `{discord_link}`        | The organization's Discord invite link                                                                |

Anything else in braces (`{foo}`, `{player:>10}`, `{event.organization}`, a stray `{`)
is left as literal text, and the editor shows a warning for it. Rendering never fails
on odd input.

### Discord timestamps

`{event_time}`, `{event_time_relative}`, `{event_date}` and `{signups_open}` expand to
Discord timestamp codes such as `<t:1763236800:F>`, where the number is the start time
in Unix seconds. Discord shows each reader the time in their own timezone, so one
message works for players everywhere.

The message box holds the raw text with the codes in it; that is what **Copy** puts on
the clipboard. Below it, _How it will look in Discord_ renders the codes in your own
timezone and language so you can check the result.

### Sending a message

1. Pick an event.
2. Start with **All org members**, the default audience: members of the selected
   organization, with no activity or membership-age cutoff. It is not a site-wide
   player search. The optional shortcuts are **Recent players** (the Discord-linked
   players of the org's most recent past tournaments, 3 by default, adjustable from
   1 to 10; never upcoming tournaments, tournaments of cancelled events or the
   promoted event's own tournament), **Active members** (anyone who signed up for or
   played an org event in the last 7/14/30/90 days, 30 by default) and **New on Discord**
   (people who recently joined the org's Discord server, newest first, including members
   without a DraftForge account). Those shortcuts retain their existing audiences;
   they are not restricted to recorded organization memberships.
3. Narrow the table only if you want. Initially search is blank, neither MMR bound is
   set, and **Hide signed up** and **Hide messaged** are off: eligible members already
   signed up or contacted remain visible. Search matches names, Discord handles and
   guild nicknames within the selected audience. **Min** and **Max MMR** filter on the
   organization's MMR for the event's game (the MMR column and the **Unknown** shown
   when the org has set none). While either bound is set, players with an Unknown MMR,
   including Discord members without an account, are left out. The chips above the
   table show what is applied. **Reset filters** returns to **All org members**, clears
   search and both MMR bounds, and turns both hide switches off, even from a shortcut.
   Switching audiences keeps the optional filters; switching events also keeps the
   filters but closes the message dialog. The list still excludes you, people without
   a linked Discord identity and players who declined this event.
4. Press **Message** on a player. A dialog opens with the template picker, the
   filled-in message, a Discord preview, **Copy** and a link to their Discord profile.
   For a Discord member without an account, the account is created from Discord only
   when you press **Message** or **Mark as sent**, never by listing or filtering.
5. Edit the message if you want. Edits apply to this message only. The counter warns
   past 2000 characters (Discord's limit without Nitro); the server refuses anything
   over 4000.
6. **Copy** the text and send it to the player in Discord yourself. DraftForge never
   sends the DM.
7. Press **Mark sent** in the dialog to record it. If you already sent a DM, the row's
   **Mark as sent** action opens the same dialog to record it: pick the template you
   used, make the text match, then press **Record as sent**. Closing the dialog
   records nothing.

On a phone the row actions sit in a menu at the end of each row, and MMR, activity and
status show under the player's name.

Each row's status shows who already messaged that player for this event and when. The
sender can undo their own send (from the dialog right after sending, or the row's
**Undo send** action) while they still have promoter access; staff and above
can undo anyone's. Undo deletes the send and its points.

!!! warning "One point per player per event"
A player earns the sender a point only once per event. If someone else already has
an earning send to that player for that event, a new send is recorded without
points, and the dashboard says so before you mark it sent. If the earning send is
undone, the earliest remaining send for that player and event earns instead.

Site admins who reach the dashboard only through their site role can mark sends, but
earn no points and are not added as org members.

Showing a contacted member does not remove contact restrictions. Imported contacts
remain read-only and block **Message** and **Mark as sent**; local repeat sends and undo
keep the rules above. See [Promotion contact sync](promotion-contact-sync.md#ticks-in-the-promotion-tab)
for external contact history and its limits. Recording a manual send is not verification
that the DM was delivered. Feature access, promoter roles and event/template organization
checks still apply.

!!! warning "Coordinated audience rollout"
Deploy the backend and frontend audience changes together. The new `all` source is
sent by the frontend and returned by the backend, including when no source is
specified; older clients do not support that enum value. The audience change needs
no database migration.

---

## Contributions

The **Contributions** tab shows the org-wide points total and a leaderboard, for all
time or a single month. A **Points** / **Entries** switcher ranks members by points or
by number of entries; the chosen month carries over, and the org total is always in
points. Members with the same value and entry count share a rank. Months are calendar months in the organization's timezone (UTC
if the timezone is missing or invalid), so a game at 11pm on Oct 31 Eastern counts
toward October.

Points come from:

| Kind            | Earned by                                                | Default points     |
| --------------- | -------------------------------------------------------- | ------------------ |
| `promo_message` | Marking a promo message sent (once per player per event) | 1                  |
| `event_host`    | Being the event's host when it closes                    | 10                 |
| `event_helper`  | Being a helper when the event closes                     | 5                  |
| `manual`        | A manual award from an org admin                         | typed by the admin |

Clicking a member opens their breakdown: each entry with its kind, event, points and
date, plus a per-month total. The breakdown never shows promo recipients or message
text. Manual award reasons are visible to org staff and above only.

### Point values and rescoring

Owners and admins open **Manage contributions** in the tab. Under **Point values**,
each kind shows its current value, the default, and a badge when it has been changed;
**Reset to default** goes back to the default.

Saving a new value asks how to apply it:

- **Future only**: new entries use the new value; existing entries keep theirs.
- **Apply to past entries**: every existing entry of that kind in this org is set to
  the new value, optionally only entries since a chosen date (the start of that day in
  the org's timezone).

Manual awards are never rescored. Every value change and rescore is written to the
`OrgLog` with the old value, new value and the number of entries changed.

### Manual awards and the ledger

**Manual award** gives any member points (1 to 1000) with a reason and a date,
optionally linked to an event. The date is read in the org's timezone, so an award
dated the 1st counts in that month. Manual awards can be edited or deleted from the
**Ledger**, which lists every entry with filters for period, kind and member.

### Points survive deletions and merges

- Deleting an event keeps its entries; they keep the event name as a label.
- Merging two accounts (claim approval or Discord merge) moves every entry to the
  surviving account. Duplicate host/helper entries for the same event collapse into one.
- Deleting the organization deletes its ledger. A site admin deleting a user deletes
  that user's entries first.

---

## Conduct

The **Conduct** tab records who showed up to each event, gives every member a show
rate, ranks members on the org page and shows event staff a turnout forecast. Staff
correct outcomes from the **Attendance** panel on the event page, with a required
reason. Consequences for low show rates (back of the line, require approval, block
self sign-up) are off until an admin turns them on in the org settings. The full guide
is [Organization Conduct](organization-conduct.md).

While Conduct is locked nothing new is recorded, but outcomes that already exist are
still finalized, voided and cleaned up as their events complete, are cancelled, reopened
or deleted.

---

## Host and helpers

On the event page, owners and admins assign one **host** and any number of **helpers**.
This works whatever the Contributions switch says; while Contributions is locked the
card shows the names without points. Anyone can be assigned, and assigning creates
their org membership if it is missing. A person cannot be both host and helper on one
event.

Host and helper points are written when the event closes (below). After that, changing
the host or helpers updates the ledger straight away, so mistakes can be fixed later.
Changing an awarded event's name, start or end time moves its points with it.

The host and helpers can also run the event's [ready check](events/roll-call.md#the-ready-check)
(through the API until the staff board ships in #534) and see and resolve the event's
ops notices. This gives them no other staff rights on the event or the organization.

---

## Completing an event

Owners and admins see **Complete** on an event in `roll_call` or `in_progress`. It moves
the event to `completed` and awards the host and helper points. Each event awards once:
if the hourly cleanup job closes the same event at the same moment, only one close
counts.

Events nobody closes are closed automatically one day after they end (`ends_at` if set,
otherwise the start time):

| State                      | Becomes     | Host/helper points                            |
| -------------------------- | ----------- | --------------------------------------------- |
| `roll_call`, `in_progress` | `completed` | awarded                                       |
| `upcoming`, `signups_open` | `cancelled` | awarded only if a host or helper was assigned |

A manual **Cancel** from the event page never awards points.

---

## Privacy

- Leaderboard rows and member breakdowns follow the org's member-list rule
  (`can_view_org_members`): anyone who may see the Users tab sees the rows. Everyone
  else, including anonymous visitors, sees only the org-wide total, plus their own row
  if they have points. With **Private members list** on, plain members see only their
  own row.
- Points are never part of the cached organization, member-list or event payloads.
  The event page shows host and helper identity only.
- Feature notes and who unlocked a feature are visible to site admins only.
- The promoter list is served only to org admins, and only while Promotion is unlocked.
