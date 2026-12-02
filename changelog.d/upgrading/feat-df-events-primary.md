`docker/.env.release` and `docker/.env.prod` now set `SITE_URL`, `DOMAIN` and
`FRONTEND_HOST` to `df.events`. Before deploying, point `df.events` at the server
and add `https://df.events/api/discord/install/callback/` to the Discord
application's OAuth2 redirect URIs, or adding the bot to a server fails at the
callback.
