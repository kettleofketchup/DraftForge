- Org-configured API connections now need consent from the destination before
  DraftForge sends anything to it. This covers pulls, MMR pushes, promotion writeback,
  retries, recovery and test calls. Consent applies to one connection, one exact
  destination origin and one capability. The destination proves it controls that
  origin by sending back a one-time code that DraftForge delivered only to the
  origin's fixed `/.well-known/draftforge/consent` path. It sends the code back
  together with the connection's DraftForge key. Holding the key alone is not enough.
  Challenge requests carry no member or promotion data and no outbound credential.
  They are rate limited per connection, per org and per destination across all orgs.
