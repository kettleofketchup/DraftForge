# Event Eligibility and Refusals

Each event decides who may sign themselves up and what happens to a member who
misses a rule. Organizers set this on the **Eligibility** tab of the event, series
and new-event defaults forms, and on the **Sign-up refusals** part of the Discord
tab. Members see every unmet rule, with how to fix it, before they fill in anything.

How the backend decides is described in [Signup Admission](signup-admission.md).

## The Eligibility tab

The tab is the same in all five forms: create event, edit event, create series event,
edit series and the organization's new-event defaults (organization settings, under
**New Event Defaults**). It holds:

- **When a member fails a rule** (`ineligible_signup_handling`):
    - *Hold the signup for staff approval* (default): the member is signed up, and an
      auto-approval event holds them as pending approval with the reasons attached.
    - *Refuse the signup and show how to fix it*: the member is not signed up and sees
      each rule they missed.

  Blocking rules (the event is closed to them, a sign-up window has not opened,
  members-only events, Maybe-only restrictions and the like) always refuse,
  whichever option is picked.
- The rank rules (Dota 2 only), the general requirements (Friend ID, verified MMR,
  complete profile), **Steam ID and proof** (see
  [Steam ID and Proof Requirements](proof-requirements.md)), **Signup Rules** and
  **Who can sign up**.

New events start from the organization's defaults, and a series copies its settings to
the events it creates.

## Sign-up refusals (Discord tab)

| Setting | Field | Default |
|---|---|---|
| **Help channel** | `refusal_fix_channel_id` | none |
| **Help channel label** | `refusal_fix_label` | `Ask an event host` |
| **Also offer the event host** | `refusal_fix_host_fallback` | on |

With a help channel, every refusal points the member to it, under the label you set,
with an **Open in Discord** link. The event host (or the organization owner when the
event has none) is listed after it unless **Also offer the event host** is off. With no
help channel, members are pointed to the host, and the label and host toggle are
hidden because they do not apply. A label left at the default is shown as
"Help channel", so it is never mistaken for the host. Clearing the channel with a blank
label restores the default.

## What members see

Pressing **Sign Up** (or **Maybe**) first asks the server whether the member can sign
up. When they can't, and the signup form could not fix it, a dialog lists every unmet
rule with its fixes instead of opening the form:

| Fix | Shown as |
|---|---|
| Profile or Steam ID | a link to the profile page |
| Proof missing or out of date | a **Submit proof** link to the profile page |
| Help channel | the channel label and an **Open in Discord** link |
| Event host | the host's avatar and name, linking to their profile |
| Sign-ups not open yet | when they open, for example "Sign-ups open for you in 3 hours" |
| Maybe only | a **Sign up as Maybe** button |

Rules the form itself collects (Friend ID, rank, rank and Battle Cup screenshots) still
open the form, so the member can fill them in. That includes a Steam ID any
[Steam rule](proof-requirements.md) requires. Staff-validated proof is not something the
form can collect, so missing or out-of-date proof opens the dialog. If the pre-check can't be reached, the
form opens as before and the server's answer is shown when it is submitted.

## What staff see

On the **Signups** tab, a signup held for approval shows **At last check:** and the
unmet rules, or **No unmet rules** when it waits only for approval. Proof reasons name
each metric and, when out of date, the age limit. Clicking it opens
the stored reasons, when they last changed, and a **Re-check** button. Profile and rank
changes refresh the stored reasons on their own. Re-check evaluates the member again and stores the new reasons; it
does not approve or reject anyone. Members never see other members' reasons.

## Reference preset

The reference preset (applied by the preset command in #587) follows the
`refusal-fix` rule: refuse, and name a ticket channel with the host as fallback.

| Field | Value |
|---|---|
| `ineligible_signup_handling` | `refuse` |
| `refusal_fix_channel_id` | the organization's ticket channel |
| `refusal_fix_label` | the organization's wording for that channel |
| `refusal_fix_host_fallback` | `true` |
