Migration `events` 0060 re-applies the 0057 status-to-placement mapping to signups that
changed after 0057 ran, so every placement matches its status before the placement
engine takes over. It only updates rows, and migrating back past it changes nothing.
