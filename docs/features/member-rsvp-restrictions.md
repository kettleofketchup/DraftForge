# Member RSVP Restrictions

Organization staff can restrict a member's RSVPs, for example after repeated late
cancels. What a restriction does is set per event, series or organization default,
so one organization can limit restricted members to **Maybe** while another ignores
restrictions entirely.

## Restricting a member

On the organization's **Users** tab, staff see a calendar button on every member
card. It opens the member's restriction dialog:

- **Add restriction:** a reason (up to 500 characters, staff only) and an optional
  expiry. Without an expiry the restriction lasts until it is lifted.
- **Lift restriction:** ends the active restriction now.
- **History:** every restriction the member has had, active or not, with who added
  and lifted it. Rows are never deleted.

A member has at most one active restriction. An expired restriction stops applying
on its own and stays in the history. Restricted members carry an **RSVP restricted**
badge on their member card and on the event's Roster tab, visible to org staff only.

Adding and lifting are written to the organization log (`add_rsvp_restriction`,
`lift_rsvp_restriction`). A profile merge moves the restrictions to the kept profile; if both profiles had an
active one, the newest stays active and the other is lifted.

## What a restriction does

Events, series and organization event defaults have a **Restricted members** setting
(`restricted_member_policy`) under signup rules:

| Setting | Value | A restricted member who signs up themselves |
|---|---|---|
| **Sign up as usual** (default) | `ignore` | is treated like any other member |
| **Maybe only** | `maybe_only` | is refused a full signup and offered **Sign up as Maybe**; a Maybe goes through |
| **Cannot sign up** | `block` | is refused both a full signup and a Maybe |

The check is one of the eligibility rules in
[Signup Admission](events/signup-admission.md), so the web, the signup form and
Discord all give the same answer. The member sees "Your RSVPs for this organization
are limited to Maybe" (or "are on hold"), with the expiry date when there is one.
The staff reason is never shown to the member.

What the setting does not change:

- **Existing signups.** A member who already holds a seat keeps it when a
  restriction is added. Under `block`, they can still cancel.
- **Staff placements.** Staff adding a member, roster changes, waitlist promotion
  and tournament stand-ins are not affected.

**Sign up as Maybe** is offered only when Maybe would be admitted: not under
`block`, not when another rule would also refuse the member, and not when the member
already holds a signup. In Discord the refusal carries a **Sign up as Maybe** button
that works like the post's Maybe button.

## API

See [API endpoints: Member RSVP restrictions](../api/endpoints.md#member-rsvp-restrictions).
