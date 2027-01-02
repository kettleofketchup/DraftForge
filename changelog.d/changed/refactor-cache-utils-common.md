- Moved the cache invalidation helpers (`invalidate_obj`, `invalidate_model`,
  `invalidate_after_commit`) from `app.cache_utils` to `common.cache_utils`, with no behaviour
  change. The structlog `logger` field changes for these events:

  | Event(s) | Old `logger` | New `logger` |
  |---|---|---|
  | `cache_invalidate`, `cache_invalidate_model`, `cache_invalidate_after_commit_failed` | `app.cache_utils` | `common.cache_utils` |

  Update any log query that filters on `logger` with `app.cache_utils`; queries on the event
  name, `system` or `subsystem` need no change.
