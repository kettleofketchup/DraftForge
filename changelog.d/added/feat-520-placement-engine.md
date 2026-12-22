- Signups are seated by the roster placement engine. Each roster's gates put a member on
  its main list, on its fill list at a tier set by how far outside the gate they are,
  in an awaiting-sort list when they fit more than one roster, or out of range. Every
  departure (withdrawal, rejection, decline, a switch to Maybe, a demotion, a ready-check
  drop) refills the open seat by the event's pre-cull promotion rule. Out-of-range members
  are never promoted, and reserved, held, captain and priority seats always come off the
  general capacity. Event staff can read `GET /api/events/<id>/rosters/`, and
  `GET /api/events/gate-metrics/` lists the gate metrics. Events with one roster and no
  gates seat members exactly as before (#520).
