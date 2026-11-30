- Event Discord DM records no longer carry the never-set `responded`,
  `response_text` and `responded_at` fields, and their DM type only offers
  "Signup Reminder". The Django admin's Discord Event DMs list drops the
  "Responded" column and filter, and the event Discord log no longer has a
  "Responded" badge that could never appear. DM clicks and outcomes stay on the
  Discord DM ledger (#1074).
