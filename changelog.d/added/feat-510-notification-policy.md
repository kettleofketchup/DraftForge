- Backend notification policy models (#510): an org-level `OrgNotificationPolicy`
  (opt-out groups, essential messages, granularity, DM fallback), per-member
  `NotificationPreference` opt-outs (global or per org), and a `MessageDelivery` record
  that outlives its event or org. `plan_deliveries` resolves opt-outs against policy in one
  batch, so essential and locked conduct messages always go out and repeated sends are
  deduplicated. Nothing sends through it yet.
