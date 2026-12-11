- Local test and dev stacks now run the images built for their own checkout
  (`:<content-hash>`) instead of the shared `:latest`, so pulling or building in one
  worktree no longer swaps the dependencies another worktree's stack runs (#1239). A
  stack whose hash image is missing pulls it on start, else falls back to `:latest`
  with a warning; `just docker::stack-tags` shows what a checkout resolves to.
