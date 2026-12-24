- The public user list (`/api/users/`) no longer includes staff and superuser flags, account
  status, join date, email, default organization, organization and league role ids, or Steam
  verification fields. The per-user detail endpoint still returns them for now.
- Refreshing every user's Discord avatar (`POST /api/avatars/refresh/`) is now limited to site
  staff. Scheduled jobs still refresh avatars daily.
