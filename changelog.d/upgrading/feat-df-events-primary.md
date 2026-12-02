`docker/.env.release` and `docker/.env.prod` now set `SITE_URL`, `DOMAIN` and
`FRONTEND_HOST` to `df.events`. Before deploying:

- Point `df.events` at the server (proxied through Cloudflare).
- In the Discord application, add `https://df.events/complete/discord/` and
  `https://df.events/api/discord/install/callback/` to the OAuth2 redirect URIs,
  and change the Activity root URL Mapping `/` to `df.events`.

After deploying, turn on the Cloudflare redirect rules that send
`draftforge.events` and `dota.kettle.sh` page loads to `df.events`.
`dota.kettle.sh` keeps serving `/api/*` and `/complete/*` for webhooks and
service callers.
