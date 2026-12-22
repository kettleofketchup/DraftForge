- Moved the internal API client modules into the apps that own them, with no behaviour change.
  Internal HTTP error logs now carry the structlog `logger` field `common.internal_client`;
  update any log query that filters on the old logger name.
