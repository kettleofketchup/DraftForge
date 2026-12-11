# Promotion credit reconciliation

An organization has one persisted promotion credit policy, with a mode and a positive
revision. Existing organizations migrate to `event`, revision 1. Receipt history records
the accounting mode used; changing a deployment setting is not a historical migration.
See [connection settings](../features/org-api-connections.md#contribution-credit).

## Accounting rules

| Mode | Eligible source reasons | Event required | Ledger event |
|------|-------------------------|----------------|--------------|
| `event` (default) | `EVENT_INVITE` | A mapped event | The mapped event |
| `organization` | `EVENT_INVITE`, `FOLLOW_UP` | No | Always empty |

`GENERAL` never earns. A credit requires a resolved promoter who is an org member and is
not the target. Otherwise an eligible contact holds uncredited, with
`promoter_unresolved`, `promoter_unmatched`, `promoter_not_member` or `self_contact`.
An unmatched target does not itself prevent promoter credit. Recorded contacts are
claims, not proof of Discord delivery.

The unit is one source contact ID within the org's stream, not a person, day or real-world
conversation. Replaying that ID does not award twice. Independently duplicated real
contacts with different source IDs cannot in general be deduplicated. In organization
mode each eligible eventless invitation or follow-up may earn separately.

Mapped invitations still share one `(org, event, target)` guard across both modes. A
second invitation is `duplicate`; an imported echo identified by an applied outbound
receipt is `echo`. Neither earns. An imported mapped invitation can void the competing
local promotion point; releasing the last imported holder can restore that local point.
Follow-ups never reserve the invitation guard or displace local points. Organization
credits remain eventless even when the receipt is mapped.

Deleting an event detaches its receipts. In organization mode surviving holders keep
their live entries; former duplicates can become independent eventless credits. These
additional awards are intentional. Echoes and retractions stay suppressed, and quarantined
identities get no new award during deletion. Deletion does not restore local points.
Legacy event-mode receipts become non-holding `not_applicable`, retaining their historical
credits. Subsequent source edits or retractions can reverse those retained credits.

Edits and deletions take effect only when the source range is imported again. Recent-ID
overlap is not a full rescan: schedule full scans for old edits/deletes and after binding
changes. Skipped IDs are not deletions. Retractions and superseding edits append reversals
rather than deleting ledger history. Reversals use the original accounting month in the
org's timezone, not the operator's current month.

## Preconditions

1. Deploy compatible policy storage, migrations and import validation first, including
   support for both-null occasion/date entries. Both modes accept them; `event` mode
   stores them with no event and no point, so legacy orgs keep importing their linked
   rows. Only then enable guild-only exports from the adapter. Do not downgrade to an executable/schema that
   cannot understand persisted organization credits.
2. Read the current mode and revision from the promotion stream in Org Settings. History
   locks ordinary mode edits (`credit_mode_locked`). Adoption preserves the desired mode;
   it does not rewrite old receipts. Once adopted, the connection owns the stream: there
   is no fallback to deployment configuration if that connection is disabled or invalid.
3. Stop imports for this stream and pause local promotion/outbound activity that could
   change the preview. Take a consistent database backup and rehearse restoration in an
   isolated environment. Reserve a maintenance window; the apply holds the org lock and
   affected event locks in ascending ID order.

## Preview, review, apply

The examples use synthetic org 7 and revision 1. Run management commands in the
operator's intended backend environment; do not copy a test environment command into a
production procedure. `just py::manage` is the repository's local management wrapper.

```sh
just py::manage reconcile_promotion_credit_mode --organization 7 \
  --expected-mode event --expected-revision 1 --desired-mode organization
```

Without `--apply` this is a read-only preview. Save its JSON securely and review:

- expected mode/revision, desired mode and SHA-256 `digest`;
- receipt status counts, live credits, voids, new awards, local voids/restores;
- affected months and event IDs;
- resolved configuration mode and `config_aligned`.

The atomic bounds are **1,000 receipts and 500 affected events**. Oversize plans fail with
`reconciliation_too_large` before writing; there is no batching or force bypass. The
receipt bound was reduced from the design's 5,000 after measured SQLite lock duration.
A 1,000-receipt test took about 5.2 seconds on the development host; that is not a
production SLA. Allow for lock contention and the SQLite 30-second busy timeout, and
schedule a smaller maintenance workload rather than raising limits ad hoc.

Apply only the reviewed digest, with a nonempty operator identifier (at most 120
characters). Replace the placeholder with the exact 64-character digest from the preview.

```sh
just py::manage reconcile_promotion_credit_mode --organization 7 \
  --expected-mode event --expected-revision 1 --desired-mode organization \
  --apply --expected-digest '<reviewed-64-character-digest>' --operator ops-review-7
```

Apply recomputes the plan under locks. `stale_plan` or `stale_policy` means stop and
preview again; even a source observation timestamp can invalidate the digest. Never
substitute a new digest without reviewing its report. `plan_divergence` rolls back the
whole transaction and requires investigation.

A real mode change reverses live external credits, changes receipt modes and resettles
in source order, atomically. It increments the policy revision and updates an adopted
connection's binding mode. It writes per-receipt audits and an org-level
`reconcile_promotion_credit_mode` audit with operator and report. Quarantined receipts
are not relinked, but they resettle under the new mode exactly as an import replay
would: the external point belongs to their Discord ID, so a quarantined holder keeps its
guard and its promoter's credit. The next rescan therefore changes nothing. A request for the already-current mode makes no
ledger, revision or audit changes.

## Resume and reverse safely

For deployment-managed streams, apply does not edit deployment configuration.
`config_aligned=false` is an explicit stop signal: imports fail closed with HTTP 409
`credit_mode_mismatch` until the configured `credit_mode` matches the persisted policy.
Align configuration, verify the stream, then resume imports and run a full source scan.
For adopted streams, verify the binding updated and outbound readiness separately.
Review month totals, receipt statuses and audit reports before ending maintenance.

To reverse policy, use the same preview/apply workflow with the **current** mode and
revision, desired mode `event`, a newly reviewed digest and an operator. This is an
audited reverse migration and may void eventless awards and restore local points. Never
reverse by deleting receipts, editing ledger rows, reducing revision numbers, or rolling
back to code that ignores the policy. Restore a backup only as a coordinated recovery
of all dependent state, not a partial ledger restore.

## Release prerequisites

A compatible validator must precede both-null adapter exports. The separate DM receiver
must be migrated and accepting durable acknowledgements before its sender is enabled;
it is not the legacy promotion writeback endpoint. Production readiness still requires
operator-owned database provisioning, backup/restore rehearsal, credentials and endpoint
wiring. Documentation and local contract tests do not establish production readiness.
