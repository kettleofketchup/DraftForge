- A tournament CSV import that fails with a server error part way through now saves
  none of its rows; previously the rows before the failure stayed saved. Rows rejected
  with a per-row error are still skipped and reported as before. The import holds the
  database write lock until it finishes (at most 500 rows).
- Clearing or changing a bracket result whose team already plays in a later match that
  is live is now refused (`409 downstream_match_live`), as it already was for a
  completed later match. Finish that match and clear its result first.
