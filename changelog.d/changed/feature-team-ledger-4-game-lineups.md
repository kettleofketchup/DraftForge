- Clearing or changing a bracket result whose team already plays in a later match that
  is live is now refused (`409 downstream_match_live`), as it already was for a
  completed later match. Finish that match and clear its result first.
