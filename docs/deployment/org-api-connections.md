# Operating org API connections

This page is for whoever runs a DraftForge deployment. What org admins see is in
[Org API connections](../features/org-api-connections.md).

Run the `python manage.py` commands below in the backend container (`/app/backend`),
not in a Celery container.

---

## What the deployment needs

| Need | Why | Without it |
|------|-----|-----------|
| `ORG_API_CREDENTIAL_KEYS` on the backend | encrypts outbound credentials | outbound credentials cannot be saved or used; inbound keys, legacy tokens and deployment promotion sync keep working |
| Celery worker and beat running `config.celery_light` | the `org-api-sync-sweep` beat entry (every 60 s) claims due pulls, tests and deliveries; `org-api-sync-cleanup-daily` (03:30) purges old runs | runs stay queued and the UI reports the worker as unavailable; nothing is lost |
| `INTERNAL_SERVICE_TOKEN` on backend and workers, worker addresses in `INTERNAL_SERVICE_ALLOWED_IPS` | the light worker has no database; it calls `/api/internal/org-api-sync/…` and Django does the work | sweeps fail with `org_api_sync_claim_unavailable` |
| Public HTTPS egress on port 443 from the backend | outbound requests leave from the backend process, not the worker | tests and runs fail with a network error code |
| `ORG_API_SCHEDULED_PULLS` (optional) | scheduled pulls; default on, except on test stacks | `false` stops scheduled pulls; manual pulls, tests and pushes still run |

### Encryption key ring

`ORG_API_CREDENTIAL_KEYS` is a JSON list of keys, newest first:

```json
[{"id": "2026-11", "key": "<base64 of 32 random bytes>"}]
```

- `id`: 1–64 characters from `A-Z a-z 0-9 _ -`, unique.
- `key`: standard base64 of exactly 32 bytes. Generate one with
  `python3 -c 'import base64, os; print(base64.b64encode(os.urandom(32)).decode())'`.
- The first key encrypts. Every key in the list can decrypt.
- If the value is missing or any entry is malformed, the whole ring is refused
  (`credential_keys_unavailable`). There is no fallback key, and the Django secret key
  is never used.

Credentials are encrypted with AES-GCM. The ciphertext is bound to the org, the
connection, the credential type and the destination origin, so copying it to another
connection or pointing the connection at another host makes it unreadable.

**Where to put it.** It is a server secret, and only the Django backend process uses
it:

- Helm: put it in its own Secret and list that Secret in `backend.extraEnvSecrets`.
  The chart loads those Secrets only into the backend (Daphne) container, not the
  migrate or seed init containers and not the frontend, Celery or Discord bot pods.
  Never put it in a Secret listed in the top-level `extraEnvSecrets`: the chart adds
  those to every pod, the frontend included.
- Docker Compose release stack: add it to `backend/.env` on the host. Never put it in
  `docker/.env.*`: those files are committed and are also given to the frontend
  container.

The Compose route is not backend-only. The release Compose file mounts `backend/.env`
into the Celery worker, Celery beat and Discord bot containers too, and
`config.settings_celery` loads it, so those processes have the variable in their
environment. They never read it: the light worker settings and the org API sync task
and internal-client modules do not reference the key ring or the crypto module, and
task messages and internal API responses carry only run and delivery IDs and lease
tokens, never credentials or keys. A release-gate test checks those modules and
payloads; it does not check container environments. Treat every container that
receives `backend/.env` as able to see the key ring.

**Back it up.** Store the key ring with the database backup but separately from it. A
database backup without its keys has unreadable outbound credentials; org admins would
have to enter every credential again. A key ring without the database exposes nothing.

### Rotating the key

1. Generate a new key and put it **first**, keeping the old one after it. Restart the
   backend. New and replaced credentials now use the new key.
2. Check every stored credential decrypts:
   `python manage.py reencrypt_org_api_credentials --dry-run`. It prints the connection
   IDs it checked, then the count, and stops with `<id>: <code>` at the first one it
   cannot read. Nothing is written.
3. Re-encrypt: `python manage.py reencrypt_org_api_credentials`. Each connection is
   locked, decrypted, encrypted with the first key, verified and saved in its own
   transaction. Running it again is safe.
4. Confirm nothing still uses the old key:

    ```python
    from org.models import OrgApiConnection
    OrgApiConnection.objects.exclude(outbound_credential_ciphertext="") \
        .exclude(outbound_credential_key_id="<new id>").count()   # must be 0
    ```

5. Remove the old key from the list, restart, and run the dry run again. It must
   finish without an error before the old key is destroyed.

## Workers and load

Each sweep claims at most 20 items. Every step is a separate internal request: one
network attempt (at most 15 seconds) or one commit of at most 500 members, then the
worker queues the next step. The internal client waits 30 seconds per step. A backend
process runs at most 4 steps at once and answers `429 busy` beyond that; the worker
retries 5 seconds later. Each org has at most 2 outbound requests in flight.

A run that holds no live lease is picked up again by the next sweep. A run older than
one hour is failed with `run_abandoned`. Runs, their checkpoints and staged pull rows
are deleted 90 days after they finish (`python manage.py cleanup_org_api_runs
[--dry-run]` does the same on demand). MMR values, deliveries and the org log are kept.

### Logs

All lines carry `system=org`, `subsystem=api_connections`, and only IDs, counts,
directions and fixed error codes: never URLs with query strings, credentials or
response bodies.

| Event | When |
|-------|------|
| `api_connection_lifecycle` | create, edit, enable, disable, issue, rotate, revoke, archive |
| `api_connection_owner_lost` | a credential owner or authorizer lost authority; outbound turned off |
| `api_connection_authority_rejected` | work refused because its authority no longer holds |
| `api_connection_pull_queued`, `api_connection_test_queued` | a run was queued (`scheduled` says which) |
| `api_connection_pull_page`, `api_connection_run_finished` | pull progress and result |
| `api_connection_delivery` | each MMR push attempt and its state |
| `api_connection_deliveries_resumed`, `api_connection_deliveries_resynced` | recovery actions |
| `api_connection_schedule_skipped`, `api_connection_schedule_failed`, `api_connection_schedule_sweep_failed` | a scheduled pull could not be queued |
| `api_connection_runs_abandoned`, `api_connection_runs_purged` | housekeeping |
| `org_api_sync_claim_unavailable` | the worker could not reach the internal API |

Promotion sends over a connection keep the `subsystem=integration` and `promotion`
events listed in [promotion contact sync](../features/promotion-contact-sync.md#logs).

## Upgrading

The `org` migrations `api_connections`, `backfill_api_connections` and the
`api_connection_*` / `promotion_*_actions` migrations after them add the connection
tables and wrap every existing token in a connection:

- A token with only MMR operations gets its own connection, enabled for inbound use.
- Every `promotion:import` token in an org, revoked ones included, goes on one legacy
  promotion connection. Each keeps its own grants until an org admin issues or rotates
  a key there, which needs explicit confirmation of the combined grants.
- No grant is widened, every key keeps working with the same rate budgets and usage
  history, and no delivery is created. Current MMRs get revision 0.

The legacy `api-tokens/` endpoints keep their behaviour, including the MMR-pair default
when `operations` is left out. New connections start empty and off.

Deployment promotion settings (`PROMOTION_SYNC_BINDINGS`, `PROMOTION_ADAPTOR_*`) keep
working unchanged for every org that has not been adopted.

## Adopting legacy promotion sync

An org whose promotion sync is configured in the deployment environment can move it to
its promotion connection, so its admins manage event bindings in Org Settings. Only an
operator can do this.

The deployment `PROMOTION_ADAPTOR_API_KEY` serves every bound org, so it is **never**
copied to an org. Adoption needs a credential the adaptor issued for this org alone. If
the adaptor cannot issue one, leave the org on the deployment settings.

```bash
python manage.py adopt_org_promotion_sync --org 41 --operator <superuser> \
  --base-url https://adaptor.example --credential-file /run/secrets/org41-adaptor --dry-run
python manage.py adopt_org_promotion_sync --org 41 --operator <superuser> \
  --base-url https://adaptor.example --credential-file /run/secrets/org41-adaptor
```

The command checks the org's deployment binding (guild and events), copies only the
non-secret bindings, and attaches the stream to the org's legacy promotion connection,
or to a new disabled one. Receipt and outbox history stay as they are. The operator
becomes the credential owner until an org admin replaces the credential. Promotion push
stays off. Delete the credential file afterwards.

| Refusal | Meaning |
|---------|---------|
| `operator_required` | `--operator` is not a superuser |
| `not_legacy_bound` | the org has no deployment promotion binding |
| `unsafe_destination` | the base URL is not public HTTPS on port 443. Private or loopback adaptor addresses cannot be adopted; keep the org on deployment settings. |
| `binding_mismatch` | the deployment binding does not match the org's Discord server or events |
| `promotion_stream_exists`, `promotion_keys_elsewhere` | another connection already holds the stream or active promotion keys |

After adoption that org only uses its connection. If the connection or its promotion
push is off, sends are held; they never fall back to the deployment adaptor. Sends
recorded before a binding took effect are held as `backlog_held` until an org admin
releases them.

### Before turning promotion push on

Leave promotion push off until the adaptor confirms durable writes for the org. The
echo reconciliation that keeps an imported copy of a DraftForge send from taking the
promotion point is in place and tested in both arrival orders, but the external writer
must also return the applied contact ID and honour the delivery ID as an idempotency
key. While it answers `writeback_disabled`, receipts stay `paused`, which is not
success. `reconciliation_required` rows still need the operator procedure in
[promotion contact sync](../features/promotion-contact-sync.md#running-the-dispatcher).

## Rollout

1. Deploy. Check migrations, that existing tokens still authenticate
   (`GET mmr-sync/` with a known key) and that deployment promotion dispatch behaves as
   before.
2. Provision `ORG_API_CREDENTIAL_KEYS`, restart the backend, and run
   `reencrypt_org_api_credentials --dry-run` (count 0 on a fresh install).
3. Confirm the worker sweep runs: `org-api-sync-sweep` in beat logs, no
   `org_api_sync_claim_unavailable`.
4. With one org: create a connection, issue its key, request
   [destination consent](#destination-consent-upgrade) and wait for the destination's
   hello, then run **Test configuration** and **Pull now** with `missing_only` and Mark
   verified off. Read the run report and
   the org log before turning on a schedule or push.
5. Widen to more orgs. Turn promotion push on only after the section above.

## Rollback

Turn work off; do not reverse migrations once connections have written data.

1. Set `ORG_API_SCHEDULED_PULLS=false` and restart the backend: no new scheduled pulls.
2. Turn connections off. Org admins use the connection's **Enabled** switch (always
   available, even when rate limited). An operator can do it for every connection from
   `python manage.py shell`, with the same locking and audit entries the switch writes:

    ```python
    from django.db import transaction

    from app.models import CustomUser
    from org.api_connections.audit import audit_connection
    from org.api_connections.config import apply_config_patch
    from org.api_connections.lifecycle import invalidate_work
    from org.models import OrgApiConnection

    operator = CustomUser.objects.get(username="<superuser>")
    ids = OrgApiConnection.objects.filter(
        enabled=True, archived_at__isnull=True
    ).values_list("pk", flat=True)
    for pk in list(ids):
        with transaction.atomic():
            c = OrgApiConnection.objects.select_for_update().get(pk=pk)
            if not c.enabled or c.archived_at is not None:
                continue
            c = apply_config_patch(c, actor=operator, patch={"enabled": False},
                                   expected_version=c.config_version)
            invalidate_work(c)
            audit_connection(c, actor=operator, action="edit_api_connection",
                             fields=["enabled"])
            audit_connection(c, actor=operator, action="disable_api_connection",
                             fields=["enabled"])
    ```

3. Queued deliveries pause (`configuration_changed`) and are not sent; queued runs are
   canceled. A request already on the wire may still complete.

Configuration, stored credentials, run history, deliveries, revisions and the org log
all stay. Turning a connection back on does not resume paused deliveries; admins use
**Resume** or **Resync** on the Recovery tab. Rolling the code back to a release
without connections leaves the new tables unused; legacy tokens keep working because
their rows are unchanged apart from the added connection link.

## Destination consent upgrade

### Existing org connections

Migration `0042_destination_consent` adds the consent/challenge/budget/suppression
tables, backfills opaque connection references and initializes outbound generations.
It creates no consent rows. Non-archived connections with any outbound direction on
get `last_error_code="destination_consent_required"`. Direction flags stay on: they
record admin intent, not permission to contact a destination.

Deploying this release pauses **all org-configured outbound traffic** without a valid
capability grant. This includes scheduled/manual pulls, MMR push, promotion writeback,
retries, resync, backlog release and data-free health tests. Org-chosen URLs have no
silent exemption. The single bounded challenge request is the only pre-consent egress.
Existing inbound data endpoints keep their normal token/operation authorization.

1. Back up the database and credential key ring; deploy and apply migrations normally.
   Do not pre-populate consent rows or copy another connection's grant.
2. Tell org admins that outbound directions are paused until their destination answers.
   Arrange for each receiver to implement the
   [receiver contract](../features/org-api-connections.md#receiving-the-challenge),
   especially the out-of-band configured DraftForge address rule. Provision dedicated
   connection keys securely; legacy/shared promotion keys cannot grant consent.
3. Keep the connection and inbound access enabled, save destination settings, then
   **Request consent** for each needed capability. Requests can be made with directions
   off. A challenge run and pending card show delivery progress, not proof of consent.
4. Confirm **Consented** per capability and check the org log. On grant, only work paused
   for `destination_consent_required` automatically reconciles, and only while the
   direction is still on. New MMR changes during a pause are retained/coalesced. Other
   pause reasons, frozen old origins and held backlogs need their normal review.
5. Test the now-consented configuration and supervise the first send/pull. Re-enable
   directions only if intended. Turning a paused direction off is always allowed;
   grant reconciliation must not restore that canceled intent.

Scheduled pulls wait without advancing their due time or emitting repeated canceled
runs. Send-time consent failures cancel pull/test runs and pause MMR/promotion rows
without consuming send attempts. Histories and UI use the fixed
`destination_consent_required` reason, not a remote response body. Neither retries nor
admin recovery can bypass the central send check or the origin-bound transport permit.
An already-open request may still complete when access is withdrawn.

### Deployment-managed promotion and attestation

**Unadopted deployment-managed promotion** is an explicit exemption. The operator
chooses the deployment `PROMOTION_ADAPTOR` `BASE_URL` (environment
`PROMOTION_ADAPTOR_BASE_URL`); org admins cannot choose that URL. Its separate deployment
transport remains unchanged and does not require connection consent. This exemption
is not available for an org-configured URL.

**Adopted streams are gated**, including streams adopted before this release. Adoption
never proves destination consent. `adopt_org_promotion_sync` prints the pause notice;
there is no fallback to deployment dispatch after adoption. Prefer a dedicated
connection key and destination hello for `promotion_push`.

If an existing deployment receiver cannot yet implement hello, an operator may attest
**only for the adopted connection** of that org (`OrgApiPromotionAdoption.connection_id`
must equal the connection ID) and only for `promotion_push`. Its canonical origin must
also equal the current deployment `PROMOTION_ADAPTOR` `BASE_URL` origin. Sharing that
origin without adoption is insufficient. MMR pull/push cannot be attested.

Run inside the Django backend; replace placeholders with reviewed local values:

```bash
python manage.py attest_destination_consent --connection <connection-id> \
  --capability promotion_push --reason '<verified deployment receiver agreement>' \
  --operator <superuser-username>
```

`--operator` is optional; if omitted the audit actor is null, never a fabricated user.
The reason is required. This creates a **30-day** operator-attested grant, writes an
org audit entry and structured log, and queues the same reconciliation as a hello.
Monitor expiry and re-run the reviewed command before expiry, or move to destination
hello. Automatic nonce renewal applies to destination-source consent, not attestation.

Attestation remains bound to origin, outbound auth/generation, current adoption and
current deployment origin at send time. Removing/changing adoption, changing the
connection origin/credential/auth, changing the deployment origin, expiry or an
operator block ends it. Inbound key rotation/revocation alone does not end attestation:
a key was not its proof. This is a restricted deployment migration path, not a general
way to approve arbitrary org destinations.

### Renewal, budgets and suppressions

Destination grants last 30 days. `org-api-consent-renewal-daily` calls the light task
`config.tasks_org_api_sync.org_api_consent_renewal` daily (04:45 in the configured Beat
time zone). It starts in the final seven days, only for enabled directions on enabled,
non-archived connections, and uses the outbound principal as requester. One attempt per
connection per day uses the same challenge/hello proof. The ordinary sweep sends it;
the cleanup route expires unanswered/stuck challenges without resending. Expiry pauses
work if no fresh proof arrives. Keep worker, Beat and the internal token/IP allowlist
healthy; clearing a suppression never grants consent.

Admission counts reservations atomically, including queued/failed challenges over the
last 24 hours. Limits apply across all orgs using both the canonical origin and the
**registrable domain** (eTLD+1). The bundled public-suffix list uses private suffixes
with network fetching disabled, so unrelated private-suffix tenants do not share a
domain budget. IP literals use the address as their domain key; an unknown suffix
falls back to the final two host labels. Shared/CDN pinned IPs are not budget keys.

| Scope | Limit |
|-------|-------|
| Connection | 1 open challenge, 10-minute cooldown after send, 6/day |
| Org | 20/day; challenges also share the 2 concurrent outbound requests/org |
| Origin **and** registrable domain, across all orgs | Shared spacing of 1/minute; first-time pool 30/day and 5 distinct orgs/day |
| Renewal at origin **and** domain | Separate 60/day pool; shares minute spacing but not first-time/distinct-org caps |
| Unanswered | 5 consecutive expired/undelivered/unknown-connection challenges per (destination key, org) suppress only that org for 7 days |
| `410 Gone` | 30-day whole-origin suppression of new first-time challenges only; no sibling-domain suppression |

Automatic unanswered/410 suppressions do not invalidate live consent. Renewals of live
grants can continue under their separate pool even after a `410`; a receiver withdraws
an existing capability through `draftforge.consent_withdraw`. `404`/`401`/`403` mean
unknown connection and must never be interpreted as whole-origin opt-out.

Operator blocks **do** invalidate matching grants and refuse new challenges before
DNS. Set `ORG_API_CONSENT_BLOCKED_ORIGINS` as a comma-separated list of canonical HTTPS
origins or exact registrable domains, for example
`https://adapter.example:443,blocked.example`, and restart the backend after changing
it. A domain block covers its subdomains; it is not a URL/path wildcard. Setting blocks
and database operator suppressions both apply.

```bash
python manage.py org_api_origin_suppression --list
python manage.py org_api_origin_suppression --add https://adapter.example:443 --days 7
python manage.py org_api_origin_suppression --add blocked.example --org 123
python manage.py org_api_origin_suppression --clear https://adapter.example:443
python manage.py org_api_origin_suppression --clear blocked.example --org 123
```

Omit `--days` for an indefinite operator block. `--org` restricts the block to one org;
omitting it makes the block global. `--clear` removes only the matching **operator**
entries, never automatic opted-out/unanswered entries or setting blocks. With `--org`,
clearing is restricted to that org; without it, clearing removes operator entries for
that key across all org scopes, including global entries. Adding a block immediately revokes matching consent. Clearing it does
not resurrect that consent: request a fresh hello or eligible attestation afterwards.

Monitor consent expiry, paused reason counts and challenge outcomes. Consent audit
entries use `api_connection_consent_requested`, `api_connection_consent_granted`,
`api_connection_consent_revoked` and `api_connection_consent_attested`. Consent logs
carry `system=org`, `subsystem=api_connections`; inbound rejection logs use
`subsystem=integration`. Keep only IDs, capability, fixed reasons and coarse host/outcome
metadata. Never record nonces, keys, credentials, response bodies or full URLs.

### Residual risks and receiver checks

- **T13 — public request-body echoes.** An origin that publishes bodies received at its
  root well-known path leaks the proof and effectively delegates origin control. Do
  not use request-bin style receivers. Restrict access to receiver logs and diagnostics;
  never forward the nonce to an admin/browser. Short expiry and suppression reduce,
  but cannot remove, this risk.
- **T20 — cross-org onboarding delay.** A malicious entitled org can exhaust the shared
  first-time allowance and delay another org's onboarding by up to a day. It cannot
  revoke another org's live grant through unknown-connection responses or automatic
  suppression. Renewals have a separate pool; investigate sustained first-time budget
  exhaustion and use operator blocks where warranted.
- **T21 — destination takeover.** A lapsed domain or dangling CNAME with a valid TLS
  certificate can receive traffic until consent expires, at most 30 days without a
  fresh hello. DNS pinning is not ownership continuity. Monitor domain/DNS ownership
  and revoke/block promptly rather than waiting for expiry.

A forged challenge must never choose the URL receiving a key. Require receivers to
use only their preconfigured DraftForge address and return `404` for unknown tenants.
Do not relax this rule to accommodate a receiver that follows challenge callback URLs.

## What has and has not been verified

The automated suites cover the transport (address pinning, TLS host checks, redirect,
proxy, size and deadline limits) against local sockets and synthetic certificates,
PostgreSQL races for keys, pulls, deliveries and the promotion stream, both echo
arrival orders, migrations of existing tokens, and the full UI flow in Playwright with a
simulated external service inside the test backend. None of them calls a real external
service. Before relying on a specific service, run **Test configuration** and a
supervised first pull against it, and confirm its acknowledgement and idempotency
behaviour for pushes.
