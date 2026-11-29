"""Signup (RSVP) domain of the events app.

- admission: self-serve signup admission and refusal messages.
- capacity: seat counts and the event row lock.
- history: signup history reduction and cursors.
- ledger: the signup ledger (actors, means, record_signup_change).
- line: the signup line (order, waitlist rank, place restore).
- line_backfill: line backfill and waitlist realignment for migrations and commands.
- overrides: staff overrides and staff reasons.
- window: which tournaments have user signups open.
"""
