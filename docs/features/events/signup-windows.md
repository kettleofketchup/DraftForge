# Sign-up Windows

Sign-ups can open earlier for staff and contributors than for everyone else, and can
close at a set time. The settings live on events, series and the organization's new
event defaults, in the **Sign-up windows** section of each settings form. A series
copies them to the events it creates like its other settings.

With every setting at its default, sign-ups behave exactly as before: they open when
the event moves to *Signups open* and close when roll call starts.

## Ranks

Every member has the **normal** window. Two ranks can open earlier:

| Rank | Who | Setting |
|---|---|---|
| Staff | Anyone who can run the event: organization staff, league staff, the host and helpers | `staff_signup_lead_minutes` |
| Contributors | Members with at least `contributor_min_points` all-time contribution points in the organization (needs the Contributions feature) | `contributor_signup_lead_minutes` |
| Everyone | All members | the normal open time |

A lead is the number of minutes before the normal open time that the rank may sign up
(up to 30 days). An empty lead turns that rank's window off. A member who holds
several ranks gets the earliest window.

The normal open time is the event's sign-up open time (`signups_open_at`), set by the
series' **open sign-ups** policy or when staff open sign-ups by hand. Opening sign-ups
by hand sets the open time to now when it was empty or later, so the early windows
apply from that moment.

The event moves to *Signups open* at the **earliest** window, so the Discord post goes
out then and early ranks can use its buttons. Members whose window has not opened are
refused with `signup_window_not_open` and a `wait_until` fix naming their own opening
time, on the web and in Discord.

On a [members-only](signup-admission.md#members-only-signups) event, a non-member is
refused for membership first: the window reason comes after it, so they are never
told to wait for a window they could not use.

## Closing

| Setting | Values | Default |
|---|---|---|
| `signup_close_mode` | `roll_call`, `start`, `end` | `roll_call` |
| `signup_deadline_hours` | hours before the start, 0 to 1440 | empty |

- **When roll call starts** (`roll_call`): today's behaviour.
- **At the start** (`start`): sign-ups stay open through roll call and close at the
  scheduled start.
- **When the event ends** (`end`): sign-ups stay open through roll call and the
  running event, and close at the event's end time, or when the event finishes if it
  has none.

A deadline closes sign-ups that many hours before the start. When a deadline and a
close mode both apply, the earlier one wins. A sign-up after the close is refused
with `signup_window_closed`.

### Late sign-ups

Under `start` or `end`, a member who signs up after the scheduled start, or while
roll call or the event is running, joins the **waitlist** and is marked as a late
sign-up. Late sign-ups are not promoted automatically while roll call or the event is
running; staff place them by hand. A member who dropped out cannot reinstate their
old place while sign-ups are late; signing up again puts them on the waitlist.

## What members see

- **Discord:** when any window setting differs from the default, the sign-up post
  lists each rank's opening time and the close time, in the reader's own timezone.
  During a late window the post says late sign-ups join the waitlist. The sign-up
  buttons are hidden after a timed close once the post is next updated.
- **Web:** the event page shows "Sign-ups open for you" with the member's own
  opening time while they wait, and the refusal reasons above.

## API

```http
PATCH /api/events/{id}/
PATCH /api/events/repeaters/{id}/
PATCH /api/events/defaults/{id}/
Content-Type: application/json

{
  "staff_signup_lead_minutes": 1440,
  "contributor_signup_lead_minutes": 360,
  "contributor_min_points": 5,
  "signup_close_mode": "end",
  "signup_deadline_hours": null
}
```

## For developers

- The window maths is pure, in `backend/events/signup_windows.py`.
- Ranks come from `events/eligibility/ranks.py`; the contributor test is
  `is_contributor` in `org/standing/api.py`.
- The refusal reasons come from `events/eligibility/checks/window.py` inside
  `decide_signup`, the same choke point as every other admission rule.
- `Event.signups_first_open_at` stores the earliest window; the beat task
  `open_scheduled_signups` opens events by it.
