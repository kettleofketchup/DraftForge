- Reading a user's detail page (`GET /api/users/<pk>/`) now returns only the public profile (names,
  avatar, Discord id, Friend ID and positions) unless the viewer is that user or site staff,
  closing the per-user route to the fields the public user list already hides (#1319).
- Staff and Admin badges on other people's profiles now show only to site staff.
