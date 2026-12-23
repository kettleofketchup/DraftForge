"""Signup (RSVP) domain of the events app.

- admission: the single self-serve admission choke point (admit_signup, decide_signup, SignupRefused).
- capacity: seat counts and the event row lock.
- creation: MAIN/Maybe mutation leaves under the caller's event lock.
- friend_id: staff filling a held signup's missing Friend ID.
- gates: read-only event state/flag gates and reason construction.
- history: signup history reduction and cursors.
- input: the profile fields a signup form writes (web and Discord).
- ledger: signup actors and writes, event resolution, and retention orchestration.
- lifecycle: sign up, tentative, decline, staff add, approve, reject, confirm,
  unconfirm and withdraw.
- line: the signup line (order, waitlist rank, place restore).
- line_backfill: line backfill and waitlist realignment for migrations and commands.
- merge: merging one user's signups into another's.
- on_behalf: a member signing up another member (actor and target reasons).
- overrides: staff overrides and staff reasons.
- placement: which eligibility rules a staff placement overrides, and when staff may place.
- recording: how a signup step is written to the ledger.
- records: organization-wide signup record reduction and CSV rows.
- views_records: organization-wide ledger, records, and export endpoints.
- registration: whether a user plays in an event (lobby access).
- reinstate: admission-aware Restore; historical roll-call restores delegate to void.
- reread: cache-bypassing reads before a locked signup step.
- requirements: requirement checks and a new signup's starting status.
- serializers: the signup and signup history API serializers.
- transfer: giving a signup place or swapping two held places atomically.
- views: the signup viewset and the signup actions on events.
- void: staff void of a withdrawal, restoring the recorded place.
- waitlist: waitlist positions, promotion into free seats, and demotion.
- window: which tournaments have user signups open.
"""
