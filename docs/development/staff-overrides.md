# Staff Overrides

Staff actions sometimes break a rule on purpose: placing a player on a full roster,
admitting someone below an MMR gate, going over a team's stand-in cap. Every endpoint
that lets staff do this uses one contract, in `backend/events/signups/overrides.py`: one policy
check, one `409` body, one request shape and one frontend dialog. Endpoints never invent
their own confirm flag or error body.

The policy settings live in [Organization Settings](../features/organization-settings.md#staff-placement).

## Violations

A service describes each broken rule as a `Violation`:

| Field | Meaning |
|---|---|
| `code` | stable machine code, e.g. `over_capacity`, `below_min_mmr` |
| `rule` | rules-register name, e.g. `override-warning`, `staff-override` |
| `message` | server-rendered English naming the rule and the value ("MMR 2,400 is below Roster A's 3,000 gate") |
| `category` | `seating`, `eligibility` or `team` |
| `blocking` | set by the policy check, never by the caller |
| `params` | structured values so the client can format or translate later |

## Policy

`check_overrides(violations, *, org_settings, acknowledged, reason)` applies the org's
`staff_override_policy` and returns the overridden codes. `resolve_overrides` takes the
same arguments and also returns which codes were prompted and the trimmed reason
(`None` when nothing was prompted). `org_settings=None` means the defaults: `silent`,
every code ticked.

| Violation | `silent` | `confirm` | `block` |
|---|---|---|---|
| Seating code (in `ALL_CODES`), ticked in the warning set | passes | prompts until acknowledged | refused (`blocking: true`) |
| Seating code, unticked | passes | passes | passes |
| Eligibility or team code (outside `ALL_CODES`) | prompts | prompts | prompts |

- Codes that pass without a prompt are still returned as overridden, with a `null`
  reason, so the ledger records them.
- One blocking violation refuses the whole action. The `409` then lists every
  prompted and blocking violation, so staff see everything at once.
- A reason is required only when something was prompted: trimmed, 1 to 500 characters.
- Acknowledging a code that was not raised is ignored. A violation that appears between
  the prompt and the retry is not covered by the earlier acknowledgement and prompts
  again.
- Recording the overridden codes and reason (event ledger, `TeamLog`) is the caller's
  job.

Blocks go through `notify_override_blocked`, which logs `override_blocked`
(`system="events"`, `subsystem="overrides"`). Every check logs `override_checked`.
An operations notice for blocks follows once notice routing (#561) lands.

## Wire format

Request fields, read by `parse_override_request(request.data)` (or nest
`OverrideRequestSerializer`):

```json
{"acknowledged_codes": ["over_capacity"], "reason": "Captain asked for a sixth"}
```

Both are optional. There is no boolean confirm field.

The global DRF exception handler (`app.exception_handler`) renders the two exceptions,
so a view or service only has to raise them:

=== "409 OverrideRequired"

    ```json
    {
      "code": "override_required",
      "blocked": false,
      "violations": [
        {
          "code": "below_min_mmr",
          "rule": "staff-override",
          "category": "eligibility",
          "message": "MMR 2,400 is below Roster A's 3,000 gate",
          "blocking": false,
          "params": {"mmr": 2400, "min_mmr": 3000}
        }
      ]
    }
    ```

=== "400 OverrideReasonRequired"

    ```json
    {"code": "override_reason_required"}
    ```

`blocked` is true when any violation is blocking. A blocked override is a `409`, not a
`403`, so the client has one code path.

## Backend usage

```python
from events.signups.overrides import parse_override_request, resolve_overrides

parsed = parse_override_request(request.data)
result = resolve_overrides(
    violations,
    org_settings=get_org_settings(event.organization_id),
    acknowledged=parsed.acknowledged_codes,
    reason=parsed.reason,
)
# perform the action, then record result.overridden and result.reason
```

`events/tests/test_overrides.py` has a complete example view.

## Frontend usage

- `~/components/api/overridesAPI` holds the Zod schemas and the guards
  `getOverrideRequired(err)`, `isOverrideRequiredError(err)` and
  `isOverrideReasonRequiredError(err)`.
- `useOverrideRetry(action)` calls `action({acknowledged_codes: []})` first, opens the
  dialog on a `409`, and resends `{acknowledged_codes, reason}` with every code
  acknowledged so far when staff confirm. The first attempt has no `reason` key.
- `OverrideWarningDialog` lists each violation by rule and message and requires a
  reason. When `blocked` is true it marks the blocking rows, has no Confirm button, and
  links org admins to the Staff placement settings; other staff are told to ask an org
  admin.

```tsx
const retry = useOverrideRetry(
  (ack) => placePlayer(eventId, { user_id, ...ack }),
  { onSuccess: () => toast.success('Placed') },
);

<PrimaryButton onClick={() => void retry.run()}>Place</PrimaryButton>
<OverrideWarningDialog {...retry.dialogProps} organization={organization} />
```

An endpoint that takes its own `reason` (a staff note on the action) shares the field
with the override contract. Put the caller's reason first and spread `ack` after it:
the first attempt sends the caller's reason, and a retry sends the dialog's reason.

```tsx
const retry = useOverrideRetry((ack) =>
  removePlayer(eventId, { user_id, reason: staffNote, ...ack }),
);
```

## Staff placement

Staff placements go through one service, `staff_place()` in
`backend/events/rosters/staff.py` (RS-23, RS-38). Its callers:

- `POST /api/events/signups/{id}/place/` (Sort, and the roster board);
- Approve (`approve_signup`);
- seat grant (`POST /api/events/roster-seats/{id}/grant/`).

Admin add (`staff_add_signup`) lets the engine decide the place and takes its
eligibility and window codes from the same `collect_violations`.

The service locks the event, works out the outcome, collects eligibility and seating
violations, runs `resolve_overrides`, then writes the row and one ledger entry. A
member already seated is never moved to make room. Captain and other special seats are
never created or forced.

### Seating codes

`backend/events/rosters/violations.py` builds these. All have `category: "seating"`:

| Code | Raised when | `rule` | Example message |
|---|---|---|---|
| `gate_outside` | The member is outside a gate on the target roster | `roster-gate` | "Reported Dota MMR 2,400 is below Upper's 3,000 gate" |
| `gate_out_of_range` | The member is beyond every band of a gate, or has no value for it | `roster-gate` | "Reported Dota MMR 4,000 is outside every band of Upper's 3,000–3,400 gate" |
| `over_capacity` | A forced main seat on a roster with no open general seat | `capacity` | "Upper is full (5 of 5); this seats a 6th player" |
| `special_seat_role_mismatch` | A seat needs a Discord role the member lacks, or the role couldn't be checked (`verified: false`) | `special-seat-role` | "Member doesn't have the Discord role this Priority seat needs" |
| `maybe_special_seat` | A Maybe member is given a special seat without `maybe_allowed` | `maybe-no-special-seat` | "'Maybe' member in a seat that doesn't allow Maybe" |
| `maybe_forced_main` | A Maybe member ends up in a main seat | `maybe-on-fill` | "'Maybe' member seated in main; Maybe members normally wait on the fill list" |

- Only the worst gate is reported: one `gate_out_of_range` if any gate is out of range,
  otherwise one `gate_outside`.
- Gates are checked only when the placement changes where the row sits. A no-op, or
  approving a member who already holds a seat, raises no gate code.
- Eligibility codes come first in the `409`, then seating codes in the order above.
- Eligibility by caller: admin add checks every reason (including the sign-up window).
  `/place/` and seat grant check only blocking reasons (conduct block, Steam account
  not found, RSVP restriction, membership), for the row's own intent. Approve checks no
  eligibility: approving is the staff answer to a hold. Rows already `staff_placed`
  skip eligibility codes.

### Policy for seating codes

- The warning set (the ticked codes in Organization Settings) also filters `block`: an
  unticked code passes even under `block`.
- `block` is a `409` with `blocked: true`, never a `403`. `403` stays reserved for
  people without event staff access.
- Under `silent` seating codes pass and are still recorded in the ledger's
  `rules_overridden`.

### Outcomes (RS-23)

The target roster is `roster_key`. "Open seat" uses the same count as promotion, so
forced rows count as seated.

| `list` | Row | Open general seat? | `force_main` | Outcome |
|---|---|---|---|---|
| `main` | any | yes | any | Main on the roster |
| `main` | holds a general seat on this roster | n/a | any | No-op (Approve changes only the status) |
| `main` | holds a seat elsewhere | no | false | `400` "No open seat on Upper. Seat them over capacity, or move them to its Waitlist." |
| `main` | on this roster's Waitlist | no | false | No-op: keeps its tier and place in line |
| `main` | not seated, not on this roster's Waitlist | no | false | Joins this roster's Waitlist at tier 0, in sign-up order, with no `over_capacity` code |
| `main` | not seated, Approve | no | false | `400` "No open seat on this roster." |
| `main` | not already in a general seat here | no | true | Main on the roster, `forced: true`, raises `over_capacity` |
| `fill` | any | n/a | n/a | This roster's Waitlist at tier 0, locked. The only way staff demote a seated member |
| `seat` | any placeable row | n/a | n/a | Into that special seat |

- Placing a row where it already is returns `200` with no ledger entry and no
  violations, so double submits are harmless.
- A seated row that moves to another roster or to the Waitlist frees its seat, and the
  roster it left refills from the line. Nobody else is moved.
- An awaiting-sort or out-of-range row with no roster target is refused with
  "Place this member on a roster first." Approve now uses the roster the member's gates
  pick, not the first roster.
- A main placement from the Waitlist gets the status promotion would have given, so a
  member with unmet requirements on an auto-approve event becomes pending approval.

### Lock and flags

| Placement | `placement_locked` | `staff_placed` | `forced` |
|---|---|---|---|
| Main, forced main, seat | `true` | `true` (not on Approve) | `true` only for a forced main |
| Explicit `list="fill"` | `true` | `true` | `false` |
| RS-23 Waitlist fallback | only if the member is restricted to Maybe RSVPs | unchanged | `false` |
| Admin add | `true` only if the engine seats them | `true` | `false` |

- Only promotion reads `placement_locked`: a locked Waitlist row is never promoted
  automatically. The fallback stays unlocked so the member is promoted in line.
- `forced` stays until the row leaves main, even after the roster drops back under
  capacity. A transfer carries `forced` and `placement_locked` with the place;
  `staff_placed` stays with each row.
- The ledger records `staff_placed` for `/place/` main and fill, `seat_granted` for a
  seat and `approved` for Approve, with the roster, list and outcome in `extra`.
- Logs: `staff_placed`, `staff_placement_overridden` and
  `staff_placement_override_required` (`system="events"`, `subsystem="rosters"`). The
  reason text is never logged.

### Frontend

- `usePlaceSignup(signupActions.place.mutateAsync)` returns `{place, dialogProps}`.
  `place(signup, target, reason?)` sends the request, opens `OverrideWarningDialog` on a
  `409`, and resends with the acknowledged codes. A cancel rejects with
  `OverrideCancelledError`, which `useStaffAction` treats as a quiet non-success.
- `useOverridePromise(send, subjectOf)` is the shared promise-based form behind
  `usePlaceSignup`, `useApproveOverride` (signups tab and roll call), seat grant and
  `useStaffPlacement`.

## Consumers

- [Staff placement](../api/endpoints.md#staff-placement) (`place/`, `approve/`,
  seat `grant/`): every call accepts `acknowledged_codes` and can answer `409` with the
  seating codes above. See [Staff placement](#staff-placement).
- [Team management](../api/endpoints.md#team-management) (`/api/teams/{id}/...`): every
  action accepts `acknowledged_codes` and records overridden codes in the team audit log.
  Only `standins/` and `replace-captain/` can answer `409`. Both check the event eligibility
  codes; the stand-in limit (`team_standin_cap`) applies only to `standins/`, and
  `replace-captain/` checks eligibility only for a new captain who is not already on the team.
- [Voiding a withdrawal](../features/events.md#voiding-a-withdrawal)
  (`/api/events/signups/{id}/void-withdrawal/`): raises `over_capacity` when the restored
  status holds a seat on a full event, and records the overridden codes in the signup
  ledger's `rules_overridden`. Staff `reinstate/` takes no `acknowledged_codes` and never
  answers `409`. While signups are open it rechecks current admission, preserves the
  recorded line where capacity permits, and records `reinstated`; a historical seat
  that no longer fits goes to the waitlist. During roll call, history-backed Restore
  delegates to the exact void only when it fits, otherwise returning `400`.
