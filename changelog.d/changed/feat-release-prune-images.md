- `just dev::release` now removes old DraftForge release images once the new stack is up.
  It keeps the running version and the one before it (the rollback target), plus
  `:latest` and content-hash tags. `DF_RELEASE_PRUNE=0` skips it and
  `DF_RELEASE_KEEP_PREVIOUS=N` keeps more versions. Before this, every release left about
  2.3G behind and the production disk filled up.
