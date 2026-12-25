- Moved the internal API server endpoints out of `app` into the apps that own them (`discordbot`,
  `events`, `tournament`), and the internal-service auth and request validation into
  `common/internal_api`, with no change to URLs, payloads, auth or log event names. The structlog
  `logger` field changes for these events:

  | Event(s) | Old `logger` | New `logger` |
  |---|---|---|
  | `internal_auth_rejected`, `internal_auth_failed` | `app.auth` | `common.internal_api.auth` |
  | `events_signup_deleted_message_cleared`, `events_signup_dedup_cleared` | `app.views.internal` | `discordbot.internal_event_views` |
  | `events_repeater_generate_failed` | `app.views.internal` | `events.views.internal` |
  | `discord_leases_swept` | `app.views.internal` | `discordbot.internal_message_log_views` |

  Update any log query that filters on `logger` with `app.auth` or `app.views.internal`; queries on
  the event name, `system` or `subsystem` need no change.
