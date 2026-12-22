- Moved the internal API client modules into the apps that own them, with no behaviour change.
  Internal HTTP error logs now carry the structlog `logger` field `common.internal_client`, and the
  `sweep_stale_leases_invalid_json` error now carries `discordbot.internal_client.discord_state`
  instead of `app.internal_client.discord`. Update any log query that filters on those old logger
  names or on the `app.internal_client` prefix.
