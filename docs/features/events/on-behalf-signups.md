# On-behalf Sign-ups

A member can sign up another member of the organization, for example a friend who
asked them to. The member who is signed up must meet every rule of the event, exactly
as if they had signed up themselves, and is told who signed them up.

The setting is off by default.

## Setting

| Field | Default | Where |
|---|---|---|
| `allow_on_behalf_signups` | `false` | Events, series and the organization's new event defaults |

Organizers turn it on with **Members can sign up other members** on the
**Eligibility** tab of the event, series and defaults forms. A series copies it to the
events it creates like its other settings, and organization defaults prefill new
events. The APIs accept it too:

```http
PATCH /api/events/{id}/
Content-Type: application/json

{"allow_on_behalf_signups": true}
```

Changing it refreshes the event's Discord signup post.

## Who can sign up whom

- The member doing the signup (the **actor**) must be a current member of the
  organization and pass the event's [members-only](signup-admission.md#members-only-signups)
  requirement. Otherwise they are refused with `actor_not_member`.
- With the setting off, the attempt is refused with `on_behalf_disabled`.
- The member being signed up (the **target**) is checked against every rule: members-only,
  sign-up windows (by the target's own rank), restrictions, proof, Friend ID and game
  requirements. Their reasons are shown to the actor, named after the target.
- The target must have finished their game profile (`profile_incomplete`) and, when the
  event requires one, have a Friend ID (`steam_id_missing`). Nobody can fill a signup
  form for someone else, so these always block, whatever
  `ineligible_signup_handling` says.
- Only a full signup (`rsvp`) can be made for someone else, not a Maybe.
- The actor's own reasons come first: when the actor may not sign anyone up, the
  target's reasons are not shown.

A refusal writes nothing. Fixes that would open the actor's own account (edit profile,
add Friend ID, join the organization) are left out; waiting for a window, contacting the
host and opening a ticket stay.

Staff adding a player is unchanged and does not use this setting.

## What members see

### Web

When the setting is on and sign-ups are open, the event page shows **Sign up a member**.
It opens a search over the organization's members. The actor's own account is hidden, and
members who already hold a signup are shown as **already signed up**. After picking a member
and confirming, the actor sees either a success toast or the refusal panel titled
"We couldn't sign up *name*" with the target's reasons.

### Discord

The signup post gets a **Sign up a member** button when the setting is on. It opens a
private member picker. Choosing a member signs them up and turns the picker message into the
outcome: a confirmation, or the refusal embed titled "We couldn't sign up *name*".
Choosing yourself points at the normal **Sign Up** button. A member with no DraftForge
account is refused with `account_unknown`.

### The member who was signed up

The target gets a direct message through the member-message choke point:
"**Actor** signed you up for **Event**", the signup's state, and how to withdraw on the event
page. It is best effort: a closed DM never undoes the signup. The signup ledger records the
actor, the means and `on_behalf`.

## API

`POST /api/events/{id}/signup/` takes `on_behalf_of`, the target's user id:

```json
{"intent": "rsvp", "on_behalf_of": 1234}
```

| Status | When |
|---|---|
| `201` | Signed up; the body is the target's signup |
| `400` | Refused, with `reasons` (same shape as a self-signup refusal), `intent` other than `rsvp`, or a non-integer `on_behalf_of` |
| `404` | No user with that id |

`on_behalf_of` equal to the caller's own id is a normal self-signup. `profile` is ignored
for on-behalf signups.

`GET /api/events/{id}/eligibility/?on_behalf_of={user_id}` previews the same decision
without writing anything.

The bot calls `POST /api/internal/discord/on-behalf-signup/` with the actor's and target's
Discord ids and the target's role ids.

## For developers

- `events/signups/on_behalf.py`: actor reasons, target profile reasons and fix filtering.
- `events/signups/admission.py`: `admit_signup(..., actor_membership=)` applies them under
  the event lock; `decide_on_behalf` is the read-only preview.
  `SignupActor.signs_up_other` decides what counts as on-behalf: a member actor other than
  the subject. Staff and system actors never do.
- `notifications/signup_receipts.py` and `notifications/renderers/rsvp.py:on_behalf_receipt`:
  the target's message, keyed by `signup_confirmation:on_behalf:{attempt_id}`.
- `discordbot/components/base.py`: `OnBehalfButton` and `OnBehalfMemberSelect`;
  `events/discord/handlers.py:handle_on_behalf_signup`.
- Frontend: `components/events/OnBehalfSignupPicker.tsx`.
- E2E: `e2e/events/on-behalf-signups.spec.ts` with the isolated On Behalf Org (pk 99).
