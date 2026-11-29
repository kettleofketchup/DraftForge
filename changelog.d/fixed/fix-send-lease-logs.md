- Attendance, profile and new-event reminders, and reminders fired from the admin Fire
  button, no longer report a failed Discord send (for example a rejected bot token) as
  "lease held by another worker". Task results now name the outcome: lease held, message
  log unavailable, send failed with its category and status, or send outcome uncertain.
  A fired reminder that fails returns "Failed to fire ..." instead of "Fired ...", and a
  fire that loses the lease to another worker no longer adds a failed Activity Log entry.
  A fire blocked by a send still in progress says "Already fired or in progress"; a lease
  left by a crashed worker is cleared by the stale-lease sweep after 5 minutes.
- Log changes for dashboards and saved queries: `new_event_notification_not_sent` is gone.
  Configured-channel reminder tasks log info `configured_send_lease_held` when another
  worker holds the lease, and `configured_send_not_delivered` (error for a failed send,
  warning when the send is uncertain or the message log is unavailable) with `reason`,
  `outcome`, `category` and `status`. Start mentions and subscriber signup reminders add
  warning `start_mention_lease_unavailable` / `signup_reminder_lease_unavailable` for
  claims that failed rather than lost to another worker.
