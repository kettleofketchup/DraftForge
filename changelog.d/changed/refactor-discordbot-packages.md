- Grouped `discordbot`'s flat top-level modules into domain packages, with no change to URLs,
  payloads, auth, Celery task names or log event names. The structlog `logger` field changes for
  the modules that log under their own name:

  | Old logger | New logger |
  |---|---|
  | `discordbot.live_messages` | `discordbot.live.messages` |
  | `discordbot.live_worker` | `discordbot.live.worker` |

  Update any log query that filters on `logger` with one of the old names; queries on the event
  name, `system` or `subsystem` need no change.
