- The public user list (`/api/users/`) is much smaller: each row now carries only the name,
  avatar, Discord and Steam ids and positions. Loading it no longer triggers an avatar refresh.
- The About page loads the maintainer from a new `/api/users/maintainers/` endpoint instead of
  downloading every user.
- Staff and Admin badges no longer show on the public users page.
