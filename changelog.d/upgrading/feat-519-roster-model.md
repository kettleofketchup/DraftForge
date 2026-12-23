Migrations `events` 0056 and 0057 add the roster tables and new event, series, org
default and signup columns, then give every existing event one `main` roster (capacity
`max_players`) and map each signup's status to a placement: waiting-list signups go on
the fill list at tier 0, held seats on the main list, everyone else is unplaced. The data
step scales with the number of events and signups and runs with the normal `migrate` on
deploy. It is reversible; migrating `events` back to 0055 drops the rosters again.
