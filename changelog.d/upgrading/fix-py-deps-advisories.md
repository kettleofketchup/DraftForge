The social-auth upgrade adds `social_django` migrations 0018 to 0022, including a data
migration that backfills the identifier key on every linked social account. They run
with the normal `migrate` on deploy; snapshot the database first as usual.

Discord logins that are mid-flight during the deploy must start again. Bookmarks or
external links to `/login/discord/` now get HTTP 405; point them at
`/login/discord/launch/` instead.
