Migration `app` 0120 adds two nullable columns to the user table, with no backfill, and
`discordbot` 0024 adds a DM kind choice. They run with the normal `migrate` on deploy.

Existing Friend IDs are checked with Steam at each member's next signup to an event that
needs one. If a burst of first signups goes over the site-wide Steam lookup budget (60 a
minute), the extra members are signed up with "Friend ID not confirmed" and checked again
at their next signup.
