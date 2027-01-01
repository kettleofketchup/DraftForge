- Staff can sort members waiting for a roster onto one with **Sort…**, seat a member over
  capacity, and get rule-naming warnings under the organization's staff override policy
  when adding, approving, sorting or granting a seat (#524).
- `POST /api/events/signups/<id>/place/` places a member on a roster's main list, its
  Waitlist or a special seat; approve and seat grant accept `acknowledged_codes` (#524).
