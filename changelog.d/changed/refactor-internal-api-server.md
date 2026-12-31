- Moved the internal API server endpoints out of `app` into the apps that own them (`discordbot`,
  `events`, `tournament`), and the internal-service auth and request validation into
  `common/internal_api`, with no change to URLs, payloads, auth or log event names. The structlog
  `logger` field changes for these events:

  | Event(s) | Old `logger` | New `logger` |
  |---|---|---|
  | `internal_auth_rejected`, `internal_auth_failed` | `app.auth` | `common.internal_api.auth` |
  | `events_signup_deleted_message_cleared`, `events_signup_dedup_cleared` | `app.views.internal` | `discordbot.views.internal.events` |
  | `events_repeater_generate_failed` | `app.views.internal` | `events.views.internal` |
  | `discord_leases_swept` | `app.views.internal` | `discordbot.views.internal.message_log` |

  `discordbot`'s views also moved into a `discordbot/views/` package, so their `logger` changes too:
  `discordbot.views` → `discordbot.views.interactions`, `discordbot.activity_views` →
  `discordbot.views.activity`, and each `discordbot.internal_<area>_views` →
  `discordbot.views.internal.<area>` (`signup` becomes `signups`).

  Update any log query that filters on `logger` with `app.auth`, `app.views.internal` or one of
  these `discordbot` modules; queries on the event name, `system` or `subsystem` need no change.
