- Add versioned hero-draft preset/configuration infrastructure, API-only owner selections,
  frozen draft snapshots and a recoverable frontend compatibility gate. **No Deadlock
  presets are enabled.** Four evidence blockers remain open: `deadlock_catalog_unverified`,
  `deadlock_eligibility_unverified`, `deadlock_asset_terms_unverified` and
  `deadlock_top_event_coverage_incomplete`. Candidate tournament orders are recorded as
  non-executable research, not Valve-official rules or a complete top-tournament collection.
- On upgrade, legacy Deadlock events/repeaters/tournaments with hero-draft auto-create on
  but no preset stop receiving new Dota hero drafts and report `deadlock_preset_required`.
  Unrelated edits remain possible unless their cascade changes invalid destination
  configuration. All existing drafts retain an explicit Dota compatibility snapshot,
  including drafts under Deadlock tournaments. Explicit reset may adopt only same-lineage
  versions; catalog conversion requires a new draft. A corrupt snapshot discovered during
  team-slot replacement terminally deletes its draft and chat instead of blocking the bracket.
- Deploy backend migrations and cache-busted compatibility-gate assets before any future
  Deadlock enablement; additive configuration alone cannot revoke cached old clients.
  PR3 will add the approved Deadlock adapter/assets, six-player UI and preset controls;
  reusable custom templates and exceptional skipped bans remain future work.
