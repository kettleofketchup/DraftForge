- Draft pull requests no longer build preview images or hold a preview slot. Converting a
  PR to draft frees its slot; marking it ready for review builds its head and queues it.
  Stacked PRs whose base predates this change keep building preview images until that
  base merges `main`.
