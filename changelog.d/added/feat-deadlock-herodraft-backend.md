- Add versioned hero-draft preset/configuration infrastructure, API-only owner selections,
  frozen draft snapshots and a recoverable frontend compatibility gate. A game's presets
  are offered only while none of its release evidence gates is open; tournament orders
  keep per-edition provenance and are not Valve-official rules or a complete
  top-tournament collection.
- On upgrade, legacy Deadlock events/repeaters/tournaments with hero-draft auto-create on
  but no preset stop receiving new Dota hero drafts and report `deadlock_preset_required`.
  Unrelated edits remain possible unless their cascade changes invalid destination
  configuration. All existing drafts retain an explicit Dota compatibility snapshot,
  including drafts under Deadlock tournaments. Explicit reset may adopt only same-lineage
  versions; catalog conversion requires a new draft. A corrupt snapshot discovered during
  team-slot replacement terminally deletes its draft and chat instead of blocking the bracket.
- Deploy backend migrations and cache-busted compatibility-gate assets together;
  additive configuration alone cannot revoke cached old clients. Reusable custom
  templates and exceptional skipped bans remain future work.
