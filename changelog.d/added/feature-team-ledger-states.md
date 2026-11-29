- Every team change now saves a read-only recorded state of the team: name, captain,
  deputy, roster, draft order, points, placement and draft MMR. Team history rows open
  the state before and after each change. Player names and avatars always show as they
  are now.
- Draft history: step back through a draft's rounds and see every team as it was right
  after each pick, including undone and re-made picks and earlier runs of a restarted
  draft. Pinned views can be shared by link. Rounds picked before this release show as
  unavailable rather than with today's teams.
- Game lineups: a game's two teams are locked when staff lock them, a lobby is created,
  the game starts or a result is entered, so later roster changes no longer change who a
  game shows as played. Staff can correct a lineup with a reason; every version stays
  in the lineup history in the match details dialog. Saving the bracket over a locked
  game records a new version for its new teams. Hero drafts show the locked teams.
  Clearing or changing an earlier result releases the lock of a later pending match it
  had moved a team into.
- New endpoints for recorded team states, draft history and game lineups; see the API
  docs.
