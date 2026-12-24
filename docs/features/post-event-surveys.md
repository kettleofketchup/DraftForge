# Post-event surveys

Organizations can collect event feedback and staff debriefs with native, versioned
surveys. Respondents sign in to DraftForge, save private drafts, review their answers
and confirm one final response per event survey. Organization staff see unattributed
answers and aggregate counts, not respondent identities.

!!! warning "External writeback is unavailable"

    Native response collection and results do not depend on an external service.
    The external survey receiver and approved database writer/storage contract are
    **not implemented**. `survey_export_available` is deliberately false, and survey
    push cannot be enabled. A configured export binding records held export intent;
    it does not establish end-to-end database writeback. See
    [operator prerequisites](#external-delivery-and-operator-prerequisites).

## Answer a survey

1. Open **Surveys** from your signed-in account menu, or follow an invitation DM to
   `/surveys/<invitationId>`. The link requires the invited account to sign in; knowing
   its UUID does not grant access.
2. Fill in the form. **Save draft** saves incomplete work privately on the server;
   it does not submit a response. Drafts are not persisted in browser local storage.
3. Choose **Review answers**, check the question version and privacy notice, then
   **Confirm final submission**. Final responses cannot be edited.

Each event survey allows one final submission per person. A different event or a
separate survey on the same event has its own allowance. Retrying after a lost success
receipt returns the submitted status without creating another response or exposing a
response ID to the respondent.

DM delivery is not required to answer: eligible open surveys appear at `/surveys` even
if Discord blocks a DM or no DM can be delivered. Paused, closed or no-longer-eligible
forms do not accept answers. Switching accounts or signing out clears private survey
query data and unmounts the previous account's form.

### What identity-hidden means

The form says:

> Your identity is not shown to organization staff, but what you write may identify you.

Organization results exclude respondent IDs, recipient groups, recipient-to-response
joins, individual completion lists and precise submission timestamps. Random response
UUIDs are not person-derived identifiers. Private invitation/completion records still
exist to authorize access, prevent duplicates and target reminders; platform operators
can access internal records. This is **not cryptographic anonymity**.

There is no minimum-cohort guarantee: small groups, aggregate count changes and answer
contents may reveal who answered. Avoid identifying yourself or others in free text
unless you intend to disclose that information.

When the event survey has an export connection, the form also discloses that answers
are sent to the configured external integration, saved locally first, and that external
delivery may be delayed or unavailable. No-export instances omit this disclosure.
The disclosure describes the instance's saved binding, not a promise that export is
currently enabled or successful.

### Session replay protection

The respondent survey shell (including pending surveys, drafts and review), organization
survey settings, event survey controls and survey results are marked with Sentry's
`data-sentry-block` to exclude their DOM content from session replay. Survey respondent
and management API requests use sensitive-request handling rather than the generic
API error-reporting path.

This is targeted protection for these surfaces, **not** a site-wide replay shutdown or
a claim that all telemetry is disabled. It does not prevent platform operators from
accessing server records, remove existing stored data, protect text copied elsewhere,
or prevent inference from answer contents.

## Configure templates

Org owners/admins manage templates in **Org Settings → Post-event surveys**. No separate survey
feature unlock is required. Create one or more templates, enter questions, choose an
audience and timing, then save through the settings dialog. New templates are disabled
and are not selected by default. Enable a template for future invitations and opt into
**Select by default on events** only when intended.

Supported questions are short text, long text, single choice, multiple choice and
integer ratings from 1 to 5. Each question can be required.

| Limit | Value |
|-------|-------|
| Questions per questionnaire | 1–50 |
| Title / question label | 1–200 / 1–500 characters |
| Descriptions | Up to 2,000 characters |
| Short / long answer | Up to 500 / 10,000 characters |
| Options per choice question | 2–50, each label 1–200 characters |

An optional **Export connection (this organization)** binds a validated destination;
**No export** keeps responses local without export rows. Binding is explicit and
same-organization only. It can be saved while external capability is unavailable,
but export intent remains held. Review the disclosure implications before binding.

### Audience and prerequisites

| Audience | Who qualifies | Required before the delivery delay starts |
|----------|---------------|-----------------------------------------|
| `attendees` | Active users with finalized, non-voided **ATTENDED** outcomes for this event | Event completed, Conduct available/enabled, attendance finalized |
| `staff` | The event's host and helpers | Event completed; Conduct is not required |
| `both` | Union of those attendees and event staff, deduplicated | Same attendance prerequisites as `attendees` |

Registration is never an attendance fallback. Pending, no-show, excused or voided
outcomes do not qualify. A finalization timestamp alone is insufficient if Conduct is
disabled. Passing the scheduled end time is not itself a survey trigger; an actual
completion transition is needed.

Staff assignments are `Event.host` and `Event.helpers`. A linked tournament uses its
own event's assignments; there is no separate tournament staff roster, captain fallback,
union of source-event staff or Discord-role filter. Eligibility to answer does not grant
configuration or results access.

### Delay, window and reminder

The editor takes the delivery delay and reminder in **hours** and the response window in
**days**. They are stored as elapsed UTC durations in seconds, not calendar days.

| Setting | Default | Allowed |
|---------|---------|---------|
| Delivery delay after prerequisites | `0` hours (immediate) | 0–720 hours (30 days) |
| Response window from opening | `7` days | 1–90 days |
| One automatic reminder after opening | `72` hours (3 days) | Positive and strictly inside the window; blank disables |

At most one automatic reminder is planned for a non-submitter. The closing deadline is
exclusive: an answer at or after it is rejected. Periodic processing can run later than
the intended opening; it does not give respondents a new full window merely because a
worker was late. Invitations/reminders use the centralized DM ledger and stable keys;
uncertain sends are not treated as confirmed delivery or resent with a new key.

### Per-event selection and audience freeze

Org admins use **Event surveys** on the event page to save the exact template selection,
including an empty selection. Without an explicit override, enabled, non-archived,
default-selected templates apply. Enabling a template does not sweep historical events
or send historical invitations automatically.

Audience membership freezes when dispatch prerequisites are first satisfied. Until then,
eligibility is recalculated. After freezing, newly added attendees or staff are not
added, including after reopen or re-selection. Removed or inactive users are suppressed
and current eligibility is checked again before access or resumed sends. Past answers
are never removed for a later eligibility change.

**Audience freeze does not lock selection.** Selection can still change during a
nonzero delivery delay. It locks event-wide at the first delivery-start boundary for
any selected instance: publication to authenticated pending/forms, or the central
invitation send-start reservation, whichever happens first. It does not wait for a
successful Discord receipt. A racing save may be rejected; refresh the event's selection
rather than assuming it saved.

Deselecting before that boundary hides access and fences pending messages. Re-selecting
reuses the same instance and frozen cohort; it does not restart clocks or add members.
With zero delay, in-app publication can lock selection as soon as prerequisites hold.

## Versions, active edits and lifecycle

Template edits affect **future event survey instances only**, including audience,
timing and export settings. Existing instances retain their original export connection
and destination even when a template is changed or unbound. Do not use a template edit
to try to retarget previously captured responses.

To change questions for an existing event, use **Edit active revision**, then
**Publish active revision**. Published question versions are immutable. Existing
responses retain exactly the questions/options they answered; later submissions use the
current revision. Wording-only edits can preserve IDs, while incompatible type/option
changes require new identities. Meaning changes must be represented as new question or
option identities, not silently pooled with the old meaning.

If a version changes during drafting or review, final submission conflicts rather than
reinterpreting the old answers. The original draft/answers remain recoverable; review
the current questions, reconcile incompatible answers and confirm again. There is no
automatic resubmission under new questions.

| Action | Effect |
|--------|--------|
| Reopen event | Pauses the same survey instance, response acceptance, invitations and reminders; preserves remaining delay/window/reminder time, existing responses and deduplication |
| Re-complete event | Resumes that instance when its prerequisites hold; no fresh seven-day window or expanded cohort |
| **Disable future invitations** on an instance | Stops future invitation/reminder sends without deleting answers; does not itself close already-open eligible forms |
| Disable/archive a template | Stops its use for future selection; not an instruction to delete or rewrite existing instances |
| **Close survey**, response deadline, or event cancellation | Stops acceptance and remaining messages; terminal instances do not reopen |
| Delete event | Closes its surveys while retaining historical event/question labels, answers and export intent |

Closing, cancellation or disabling future invitations does not cancel exports of
already accepted answers. Connection send authority still applies. There is no implicit
destructive retention policy. Account deletion removes private identity/draft state but
retains unattributed answers/export intent; account merges preserve submission finality
rather than permitting a new answer or attaching old answers to the surviving identity.

## Permissions and results

| Role | Configure templates / select / edit / close | Read results and aggregate summaries | Resume export |
|------|-------------------------------------------|-------------------------------------|---------------|
| Active site admin (`is_staff` or `is_superuser`) | Yes, under existing site-admin rules | Yes | Yes |
| Org owner/admin | Yes, own organization | Yes, own organization | Yes, own organization |
| Org staff, without admin role | No | Yes, own organization | No |
| Event host/helper or tournament assignment only | No | No | No |
| Member, respondent, outsider or anonymous visitor | No | No | No |

An invited, eligible signed-in respondent can access only their own form/draft; being
an admin or host does not allow opening somebody else's invitation. Anonymous visitors
must sign in. All management checks are enforced on the server, including cross-org IDs.

Use the organization's **Survey results** tab (available to org staff, outside
admin-only settings), or the **Event surveys** card on the event page. Both list each
survey with its state and completion count; **View results** (org staff) or **Manage
survey** (org admins) opens the survey view, whose sidebar (a drawer on phones) has
**Overview** (invited, completed, completion rate, responses, and invitation, reminder
and export state counts), **Responses**, and for org admins **Delivery** and **Edit and
close**. Responses are paged in random-UUID order,
not submission order. Results separate revisions and show individual unattributed
answers plus counts/distributions; text is not automatically summarized. Delivery,
reminder and completion reporting is aggregate only. There are no recipient-group/time
filters or individual completion lists, including through ordinary org DM history.

Export delivery APIs allow org staff to read opaque status/reason records; the survey
view's **Delivery** section and its resume action are admin-only. They omit recipient
names, precise operational times, raw remote bodies, answers and credentials.

## External delivery and operator prerequisites

Survey push is a distinct direction on an existing
[Org API connection](org-api-connections.md#survey-response-push). Neither MMR nor
promotion enablement authorizes it. Binding a connection records a destination on the
event instance; each accepted final response and its immutable export intent commit
locally before any network attempt. No binding means no export intent.

The configured schema-v1 destination defaults to
`/api/v1/organizations/{org_id}/survey-responses`; a remote organization ID can fill the
path slot. The envelope contains only:

- `schema_version`, random `delivery_id` and `response_id`, and `organization_id`;
- `event`: historical event ID/name;
- `survey`: event-survey ID, template ID and saved title;
- `revision`: revision ID and the full questionnaire, including question/option IDs;
- `answers`: question-ID keys with text, option IDs/lists or integer ratings.

It excludes respondent IDs, invitation/DM IDs, recipient group, person-derived keys and
precise submission time. Free text may still identify someone. There is no arbitrary
metadata or payload mapping. Survey requests have an 8 MiB ceiling; other connection
requests retain their existing limits. Credentials stay outside the stored envelope;
survey export does not support credential-in-body/query (`api_key_field`) auth.

### Missing prerequisites — keep push off

Actual external receiver/storage work remains outstanding. Before an operator can
qualify capability or authorize survey sends, all of the following are needed:

1. An implemented strict receiver for the bounded schema-v1 envelope, exact organization
   and explicit event binding, matching `Idempotency-Key`/delivery IDs, and narrowly
   scoped survey-write authorization (separate from MMR/promotion).
2. A database-owner-approved storage contract identifying the tables or write function,
   accepted schema, organization/event mapping, unique response/delivery constraints,
   payload-hash conflict behavior and transactional durable idempotency semantics.
3. An implemented writer for that contract and separately approved least-privilege
   credentials/grants. Do not reuse a read-only credential, widen reader grants or turn
   on a promotion writer to bypass this requirement.
4. Receiver/storage contract tests proving durable commit, concurrent duplicate handling,
   same-key/different-payload conflict and replay after a lost acknowledgement. A mock,
   health check, dry run or in-memory store is not evidence of database writeback.

A valid success acknowledgement must match `delivery_id`, use `status: applied` or
`unchanged`, and explicitly assert both `applied: true` and `durable: true`. Until the
receiver and real storage prerequisites are established, capability stays unavailable
and survey push stays off. There is no UI toggle that makes the missing implementation
safe or complete.

### Recovery contract

The local dispatcher preserves payload bytes/hash, response ID and delivery ID across
retries. A timeout might mean a receiver committed before the acknowledgement was lost;
replay must use that same key, not a new delivery. Transient network/408/429/5xx failures
back off under the shared connection policy, with at most five attempts before pausing.
Authentication, schema or invalid/nondurable acknowledgements pause for repair.

**Retry after connection repair** is explicit: it checks the expected current connection
configuration version, current authority, credential, enabled survey direction and
receiver capability. It can adopt repaired configuration only for the same saved
connection/organization, canonical origin, normalized receiver path and remote-org
binding. Stale configuration requires refresh; a changed destination is refused, never
silently redirected. Saving credentials, re-enabling a connection or later qualifying
capability does not automatically resume held exports.

Disabling/archiving the connection, disabling the survey direction, lost owner authority
or destination drift holds network work even after a survey closes. A request already
on the wire cannot be recalled. Outbound security and the shared two-request-per-org
budget still apply. In the current unavailable state, retry cannot deliver exports;
resolve the missing implementation/approval gates first, not by repeatedly retrying.

## API entry points

All routes use `/api/surveys/`; they are not WebSocket endpoints.

| Surface | Method and relative path |
|---------|--------------------------|
| Own pending surveys | `GET me/` |
| Own invitation / draft / final response | `GET invitations/<uuid>/`, `PUT invitations/<uuid>/draft/`, `POST invitations/<uuid>/submit/` |
| Organization templates | `GET/POST organizations/<org_id>/templates/`; `GET/PUT/POST/DELETE organizations/<org_id>/templates/<template_id>/` (DELETE archives with `expected_version`) |
| Event instances / exact selection | `GET/PUT events/<event_id>/` |
| Active revision / close / invitation switch | `POST <survey_id>/revision/`, `POST <survey_id>/close/`, `PATCH <survey_id>/invitations/` |
| Results / summary / export status | `GET <survey_id>/results/`, `GET <survey_id>/summary/`, `GET <survey_id>/deliveries/` |
| Explicit export resume | `POST <survey_id>/deliveries/<delivery_id>/resume/` with `expected_config_version` |

Results/export pages use UUID cursors and a maximum page size of 100. Respondent and
results APIs use private, no-store responses. A stale question version returns
`409 survey_revision_changed`; selection after delivery-start returns `selection_locked`.
Final submission requires explicit confirmation and returns only `submitted` or
`already_submitted`, never the unattributed response/delivery identifiers.
