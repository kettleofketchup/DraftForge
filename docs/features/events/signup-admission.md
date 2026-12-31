# Signup Admission and Refusals

Every self-serve signup, from the web or from Discord, goes through one admission
decision. A member gets the same answer on every path, sees every rule they missed,
and gets a next step for each one.

## How a signup is decided

Admission locks the event, re-reads it and the member, and collects reasons:

- **Event gates:** the event is not accepting signups (`event_not_accepting_signups`)
  or self-serve signups are off (`user_signups_disabled`).
- **Sign-up windows:** the member's own window has not opened
  (`signup_window_not_open`) or sign-ups have closed (`signup_window_closed`). See
  [Sign-up Windows](signup-windows.md).
- **Existing signup:** the member already holds this kind of signup
  (`already_signed_up`), or staff dropped them (`signup_dropped`).
- **Membership:** whether the event is open to members only (see
  [Members-only signups](#members-only-signups)).
- **Eligibility rules:** the event's requirements (MMR, verified MMR, Steam ID,
  complete profile, conduct, [RSVP restrictions](../member-rsvp-restrictions.md)
  and the rest).
- **Steam Friend ID:** for events that need a Friend ID, Steam has no account with
  the member's ID (`steam_account_not_found`, `block`). Steam lookups cannot run
  under the event lock, so this one step runs just before it, and only when nothing
  else would refuse the signup. When Steam cannot be reached the member is let in
  and staff see the ID as unconfirmed.

Each reason has a severity. A `block` reason always refuses the signup. A
`needs_approval` reason depends on the event's **ineligible signup handling**:

| Handling | Value | A member who misses an approval rule |
|---|---|---|
| **Pending approval** (default) | `pending_approval` | is signed up; auto-approval events hold them as pending staff approval, with the reasons attached |
| **Refuse** | `refuse` | is refused; no signup is written |

The default name describes the policy, not the status every signup gets: with
manual approval (`auto_approve` off), an eligible signup is still an RSVP waiting
for staff, exactly as before. Maybe (tentative) signups follow the same refusal
rules, but a Maybe that is admitted stays a Maybe, not pending approval.

Staff adding a member is a separate path: it does not apply the `refuse` policy and
is never blocked by eligibility. See [Staff placement](#staff-placement).

A refused attempt writes nothing: no signup, line place, roster change, ledger entry
or signup notification. On the web, profile and membership changes sent with the
signup roll back with it. In Discord, a profile step the member already completed in
an earlier request (for example a rank picked before the final screenshot) stays
saved; only the final submission is rolled back.

## Fixes

Each reason carries a primary `fix` and the full ordered `fixes` list:

| Reason | First fix |
|---|---|
| `steam_id_missing` | `link_steam`: the profile editor (`/edit-profile`). There is no Steam sign-in link. See [Steam ID and Proof](proof-requirements.md). |
| `proof_missing`, `proof_stale` | `submit_proof`: the profile page (`/profile`). See [Steam ID and Proof](proof-requirements.md). |
| `steam_account_not_found` | `link_steam`: the profile editor, to fix the Friend ID. The web modal also shows the error on its Friend ID field; Discord adds a **Re-enter Friend ID** button to a Sign Up refusal. |
| `profile_incomplete` | `update_profile`: the profile page (`/profile`) |
| `already_signed_up` | `view_event`: the event page, to manage the RSVP |
| `event_not_accepting_signups` | `wait_until`: when signups open, if the event is upcoming and has a future opening time |
| `rsvp_restricted` (Maybe only) | `sign_up_maybe`: retries the signup as a Maybe (no URL). Offered only when the restriction is the sole obstacle. |
| `account_unknown` | `log_in`: the event page, to log in with Discord; then `join_org` as for `not_a_member` |
| `not_a_member` | `join_org`: the Discord invite (server mode, when the organization's Discord link is an invite) or the organization page; none in role mode |
| `membership_unverified` | `sign_up_in_discord`: the event's signup post, else the organization's Discord server |
| `signup_window_not_open` | `wait_until`: when the member's own window opens |

After that come the event's contact options:

- With a **help channel** set, an `open_ticket` fix points to it (a Discord link when
  the organization has a Discord server), followed by the host unless the host
  fallback is off.
- With no help channel, the host alone, whatever the fallback setting says.
- The host is the event's host, else the organization owner. A host without a linked
  Discord account is still offered by profile link; with neither, the fix reads
  "Contact the event organizers".

`open_ticket` is guidance to ask in that channel. DraftForge does not create a
ticket.

## Settings

The four settings live on events, series (repeaters) and the organization's new
event defaults. A series copies them to the events it creates and cascades changes to
future events like its other settings; organization defaults prefill new events.
Organizers edit them on the **Eligibility** and Discord tabs (see
[Event Eligibility and Refusals](eligibility.md)); the APIs accept them too:

| Field | Default | Validation |
|---|---|---|
| `ineligible_signup_handling` | `pending_approval` | `pending_approval` or `refuse` |
| `refusal_fix_channel_id` | empty | empty or a Discord channel ID (17-20 digits) |
| `refusal_fix_label` | `Ask an event host` | up to 100 characters, not blank |
| `refusal_fix_host_fallback` | `true` | boolean |

```http
PATCH /api/events/{id}/
PATCH /api/events/repeaters/{id}/
PATCH /api/events/defaults/{id}/
Content-Type: application/json

{
  "ineligible_signup_handling": "refuse",
  "refusal_fix_channel_id": "123456789012345678",
  "refusal_fix_label": "Open a rank help ticket",
  "refusal_fix_host_fallback": true
}
```

Each endpoint keeps its existing permissions.

!!! note "Signing up someone else"
    When an event allows [on-behalf sign-ups](on-behalf-signups.md), a member can sign
    up another member through the same admission: the target meets every rule here,
    and the actor must be a member themselves.

## Members-only signups

`membership_requirement` decides who may sign themselves up. Staff adding a member
overrides it (see [Staff placement](#staff-placement)).

| Value | Who may sign up |
|---|---|
| `none` (default) | Anyone. A Discord click from an unknown account creates the account and the organization membership, as before. |
| `org_member` | People who were members of the organization before this attempt. |
| `discord_guild` | Members of the organization's Discord server. |
| `discord_role` | Holders of any role in `membership_discord_role_ids` (at least one role, up to 25). |

The setting lives on events, series and organization defaults, with the other
admission settings, and is edited under **Who can sign up** in the event, series and
defaults forms. A series copies it to its events. The Discord modes can only be
saved once the organization has a Discord server set.

Membership refusals always block (`ineligible_signup_handling` does not soften them):

- `not_a_member`: the person is not a member.
- `account_unknown`: a Discord user with no DraftForge account. Members-only events
  never create one; signing in on the site creates it.
- `membership_unverified`: Discord could not be asked (the bot is unreachable, the
  account has no linked Discord, or the organization has no Discord server). The fix
  is to sign up from Discord, where the click carries the member's roles.

A refused attempt writes nothing: no account, no organization membership, no signup.
A member admitted by a Discord mode gets an organization membership on their first
Discord step, so their profile can be collected across steps; a later rule can still
refuse that attempt. A Decline click on a members-only event never creates an account or an organization
membership.

!!! note "Defining membership"
    An organization membership comes from staff adding the person, or from any signup
    to one of the organization's open (`none`) events. With `org_member`, a member of
    an open event is a member for members-only ones too.
    Memberships that [Discord membership sync](../discord-membership-sync.md) marked as
    departed do not count.

### How membership is checked

- **Discord:** buttons, the signup modal and ✅ reactions send the member's roles in
  that server. The backend trusts them only when they come from the organization's
  server.
- **Server mode with membership sync:** while the organization's membership sync is
  enabled for the same server and healthy, an active member is admitted without asking
  Discord. Anyone the synced list lacks is still looked up, since they may have just
  joined.
- **Web, or a Discord step without roles:** one Discord lookup of that member, cached
  for 5 minutes (30 seconds when they are not in the server, so joining and retrying
  works), with a 1.5 second timeout. When it fails, the cached server member
  list is used; when that has no answer, the signup is refused as
  `membership_unverified`.
- The event page's preview and every check inside a database transaction read only
  cached answers or the synced member list, never Discord.

## What members see

### Web

`POST /api/events/{id}/signup/` answers a refusal with `400`:

```json
{
  "error": "We couldn't sign you up.",
  "reasons": [
    {
      "code": "mmr_unverified",
      "severity": "needs_approval",
      "rule": "require-mmr-verified",
      "message": "This event requires staff-verified MMR.",
      "params": {},
      "fix": {"kind": "open_ticket", "channel_id": "123456789012345678", "label": "Rank help"},
      "fixes": [
        {"kind": "open_ticket", "channel_id": "123456789012345678", "label": "Rank help"},
        {"kind": "contact_host", "url": "https://df.events/user/3", "label": "Ask an event host"}
      ]
    }
  ]
}
```

Before the form opens, the event page asks `GET /api/events/{id}/eligibility/` and
shows the reasons instead when the form could not fix them. The signup form stays open
with the member's input, and a focused alert lists every reason with its actions. The
one-click signup on the event page opens the same list in a dialog. A pending success
shows a dialog naming the reasons staff will review.

`profile_incomplete` carries `params.missing`, a list of `nickname`, `steam_id` and
`discord`, so the client knows whether the form (which collects the Friend ID) can fix
it. Staff re-check a held signup with `POST /api/events/signups/{id}/recheck/`; the
signup's `eligibility_checked_at` says when its reasons were stored.

`reasons` keeps the existing shape: `fix` is still the first fix, and `fixes` is
additive. Older reasons without `fixes` are read as a one-item list.

### Discord

Buttons, the signup modal and the final Dota rank, Battle Cup and screenshot steps
reply privately: a DM through the DM ledger, or an ephemeral reply when DMs are
closed. The reply is an embed listing each reason, with link buttons to the site or
the help channel. A pending signup gets the same embed titled "Your RSVP is pending
staff approval".

A ✅ reaction now gets the full set of reasons, the same as the web. Its reply can
only be a DM; with DMs closed nothing else is sent, and the reaction never posts the
reasons publicly. Each reaction is one attempt with its own ID, so a retry of that
attempt sends one DM, while removing and re-adding the reaction is a new attempt.
Reactions on messages that are not signup posts, and reactions from members without
a linked account, behave as before.

Reasons and fixes are personal. They go only to the member, never to event-wide
WebSocket groups or public channels. The `signup_refused` log records codes, means,
intent and IDs, not messages or profile data.

## Rollout

1. Apply migrations `events.0051` and `events.0052`. They only add columns with
   defaults, so existing events keep today's behavior.
2. Deploy the backend, its internal API schemas and the Discord bot together: the bot
   and backend share the refusal and reaction response contracts.
3. Older clients still parse the responses but show less: a refusal without the
   fix list, or a plain reply in Discord.

To roll back, deploy the previous release and leave the columns in place.

!!! note "Concurrency evidence"
    Admission runs under the event row lock. The test suite runs on SQLite, which does
    not exercise concurrent row locks, so the two-requests-at-once case is covered by
    design and ordering tests rather than a true race test.

## For developers

- `events/signups/admission.py`: `admit_signup` (lock, decide, refuse or create) and
  `decide_signup`. `SignupRefused` carries the exact evaluated result; refusals are
  never re-evaluated for display.
- `events/signups/creation.py`: the MAIN and Maybe write leaves.
- `events/eligibility/fixes.py`: fix routing.
- `events/eligibility/checks/membership.py` (reasons) and
  `events/eligibility/membership.py` (facts, gathered before any write);
  `discordbot/services/discord_members.py:get_member_role_ids` (lookup) and
  `discordbot/membership/hint.py` (roles sent by the bot).
- `events/eligibility_contract/`: model-free reasons and wire schemas, shared by the
  backend, the bot and Celery. The frontend's Zod comes from it:
  `just py::gen-signup-eligibility`.
- `discordbot/refusals.py`: the private embed and link buttons;
  `notifications/interaction.py`: interaction and reaction delivery through the
  member-message choke point.
- Frontend: `SignupReasons`, `SignupFeedbackDialog`, `PendingReasonsBadge`,
  `signupPrecheck.ts` / `useSignupPrecheck.ts` and `SignupAdmissionError` under
  `app/components/events/` and `app/components/api/eventsAPI.ts`.

## Staff placement

Staff add a member from the event's Signups tab (**Add User**,
`POST /api/events/<pk>/admin-signup/`). Placement overrides every eligibility rule:
membership, sign-up windows and close, Steam ID, profile and MMR requirements,
proof, conduct and RSVP restrictions. The backend decides which rules a placement
overrides by evaluating the member as if they signed themselves up, without
enforcing the result.

- A member who meets every rule is added in one step, as before.
- Otherwise the request returns the shared staff override `409`
  (`code: override_required`) listing each rule as an `eligibility` violation.
  These always need confirmation, whatever the organization's staff override policy,
  and are never blocked by it. Staff confirm in the override dialog with a reason;
  the client resends with `acknowledged_codes` and `reason`. Acknowledging without
  a reason returns `400` `override_reason_required`.
- The `staff_added` ledger entry records the reason and the overridden codes
  (`rules_overridden`), shown in the event's History tab.
- Event state and duplicates are not eligibility: placement is allowed in the states
  the sign-up close mode accepts (`end` also allows a running event) and always
  during roll call, and a member who already holds a signup is refused.

A placed signup is never held or refused by eligibility later. Its status ignores
eligibility (an auto-approve event approves or confirms it), waitlist promotion does
not hold it for approval, and re-checks only refresh the stored reasons staff see.
The member signing up again or switching to Maybe ends the placement.
