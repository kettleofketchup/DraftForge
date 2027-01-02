- The event page has one **Roster** tab in place of Signups and Waitlist: a board with
  each roster's Sign Ups, Waitlist and Priority tracks, staff seat tiles and the Awaiting
  roster and Outside skill range panels. Every row is one height, the Waitlist is in line
  order grouped by tier, and staff place members with **Sort** / **Place** and a row menu.
  Old `/signups` and `/waitlist` links open the Roster tab.
- Roll call leaves out members who are outside every roster's skill range.
- `GET /api/events/<id>/rosters/` is readable by anyone who can see the event. Held-seat
  notes and Discord ids stay staff-only, the fill list is in public line order, and
  priority seats carry their Discord role name and colour.
