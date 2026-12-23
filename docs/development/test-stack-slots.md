# Test Stack Slots

Every git worktree runs its own test stack. Each stack lives in a **slot**: a compose
project, a host HTTPS port and a base URL that belong to exactly one worktree. Several
worktrees can run Playwright at the same time without stopping or recreating each
other's containers.

The dev stack is separate. It is always compose project `df-dev`, one per machine.

!!! warning "Merge main into a worktree before using its test stack"
    Worktrees on branches without this feature still run the old code. There,
    `just test::down` / `test::stop` stop **every container on the host** (all slots,
    `df-dev`, anything else), and `just test::upd` recreates project `df` with that
    worktree's mounts, taking slot 0 from whoever holds it. The new code can only
    detect a takeover and name the culprit; it cannot prevent it.

## Slot model

| | Slot 0 | Slot N (1-11) |
|---|---|---|
| Compose project | `df` | `df-sN` |
| Containers | `frontend`, `backend`, `redis`, `nginx`, `df-celery-*-1`, `df-discord-bot-1` | `frontend-sN`, `backend-sN`, `redis-sN`, `nginx-sN`, `df-sN-celery-*-1` |
| HTTPS port | 443 | `10443 + N*1000` (11443, 12443, ... 21443) |
| HTTP port | 80 | not published |
| Base URL | `https://localhost` | `https://localhost:<10443+N*1000>` |
| Discord bot + celery beat | on | off (`just test::background on` to enable) |
| Discord/Steam tokens | real | blanked while background is off |
| Redis data | volume `df_redis_data` | volume `df-sN_redis_data` |

There are 12 slots (0-11). Slot 0 is exactly the stack CI and older docs assume.
Slots N ≥ 1 publish HTTPS only: nginx's HTTP→HTTPS redirect drops the port, so an HTTP
port would send the browser to slot 0.

nginx publishes these ports on every host address, so other devices on the network can
open a slot by the machine's `.local` name. Export `DF_PUBLISH_ADDR=127.0.0.1` before
`just test::upd` to publish on loopback only; the helper's port checks then ignore
listeners on other addresses. `https://localhost` still works: browsers, Playwright and
curl fall back from `::1` to `127.0.0.1`.

The dev stack (`df-dev`) uses containers `frontend-dev`, `backend-dev`, `redis-dev`,
`nginx-dev`, `backend/.redis_data-dev`, and ports 80/443. It cannot run at the same
time as test slot 0; the helper refuses before any container starts.

### Where the state lives

- `docker/.env.slot` (gitignored, per worktree): `DF_SLOT`, `DF_SUFFIX`,
  `COMPOSE_PROJECT_NAME`, `DF_HTTPS_PORT`, `DF_HTTP_PORT`, `DF_BASE_URL`,
  `DF_BACKGROUND`, `DF_WORKTREE`, `DF_SLOT_TOKEN`, `DF_REGISTRY`. Only
  `DF_BACKGROUND` is user-controlled (through `just test::background`); the rest is
  rewritten on every allocation. Do not edit it or copy it to another worktree.
- Registry: `<git common dir>/df-slots/slot-N`, shared by every worktree of the repo.
  Each reservation records the owner worktree, a token and a `last_used` lease.

### Allocation

The first allocating verb in a worktree (`test::up`, `upd`, `setup`, `build`, `pull`,
or `just test::slot`) picks a slot, in this order:

1. this worktree's existing, valid reservation;
2. a slot whose running containers already belong to this worktree (adoption; this is
   how a pre-slots `df` stack becomes slot 0 for the worktree that started it);
3. the lowest free slot: no live reservation, no foreign containers, ports free.

Before steps 2 and 3, allocation reaps every other worktree's slot (0 included) whose
**last activity is older than 4 hours**, or 1 hour when its owner's work is done
(see [Auto-reap](#auto-reap)).

If no slot is free after that, an N ≥ 1 reservation with **zero containers** and a
lease older than **7 days** is reclaimed (oldest first).
Otherwise allocation fails and lists every reservation with its owner, container count
and lease age. `DF_SLOT=<n>` in the environment requests one specific slot.

`backend/test.db.sqlite3` is gitignored, so a fresh worktree has none. `test::up` and
`test::upd` pull the cached test-db image and extract the DB (`db::populate::all`) when the
file is missing or empty, so the stack never starts against an empty database. An
existing DB gets this checkout's pending migrations first (`manage.py migrate` on the host,
a few seconds when there are none). One that no longer migrates, such as a DB from before
a migration squash, is replaced from the cached image. A DB left on an older schema would
otherwise 500 every request that reads a newer table or column, including the Celery
beat tasks' internal API calls.

Under a rootless engine (podman, rootless Docker) the backend's uid 1000 is a subuid on
the host (100999 for a subuid range starting at 100000), and a DB file the host creates
is read-only to it ("attempt to write a readonly database"). Every recipe that creates or
replaces a stack's DB runs `scripts/container-access.sh db`, which grants that uid `rw` on
the DB and its `-wal`/`-shm` sidecars (mask `rw`) and `rwx` on `backend/` itself. `backend/`
also gets default entries for both uids, so sidecars SQLite creates later (with the DB's
`0664` mode) are writable by both sides: an in-place `db::populate::*` while the stack has
the DB open, or a backend that connects while a host populate holds it, keeps working
without a restart. The default entries are `rwx`: a file's mask (from its create mode)
still caps it at `rw`, and directories created under `backend/` later (a new app arriving
in a merge) stay traversable for the backend. Directories created while the defaults were
still `rw-` are repaired the next time one of these recipes runs. Recipes that replace
the file stop the backend and celery worker first and start them again afterwards;
frontend and nginx never need a restart for this:

- test DB: `test::up`/`upd` (even when the file already exists), `db::reset-test`,
  `db::populate::fresh`
- test and dev DBs: `db::touch-dbs`, so every `db::migrate::*`, `dev::debug` and `dev::mac`
- dev DB: `dev::up`

The same recipes that start a stack (`test::up`/`upd`/`setup`, `dev::debug`/`mac`/`up`,
`dev::release`, `prod::up`) run `scripts/container-access.sh dir backend/media`, which
grants `rwx`/`rw` on the host-owned entries under `backend/media` (skipped when it does
not exist; the backend then creates it). No manual `setfacl` or restart is needed for the
backend. With rootful Docker (CI) the script does nothing; without `setfacl`
it warns. `DF_CONTAINER_HOST_UID` overrides the detected uid (empty skips the grant).

Read verbs (`ps`, `logs`, `top`, `exec`, `restart`, `down`, `stop`, Playwright tasks)
never allocate. They fail if the worktree has no slot, or if another worktree has
taken it since (`slot N now belongs to <owner>; run just test::slot`).

`just test::run` never allocates either, and never runs in the slot's project. Every run
gets an ephemeral `df-run-<hex>` project with its own `redis-run-<hex>` (tmpfs), removed
afterwards; it shares only the worktree's bind-mounted test database with the slot. This
keeps two things apart:

- `just test::pw::run` FLUSHALLs the slot's Redis, which would wipe a suite's fixture
  bindings, locks and channel groups mid-run;
- the slot's stack never adopts a dependency the run started, so the run's cleanup cannot
  remove the slot's `redis` (or anything else) from under a running stack.

The slot only decides the tokens: a run from a worktree whose slot blanks them (N ≥ 1 with
background off) blanks them too; slot 0, or background on, keeps them. To act on the
running stack itself, such as invalidating its cache, use `just test::exec backend '<cmd>'`.
Ctrl-C, SIGTERM and SIGHUP all run the removal. A run
killed with SIGKILL leaves the project behind (usually just its `redis-run-<hex>`
container); see [Orphaned `test::run` projects](#orphaned-testrun-projects).

## Images

Each stack runs the images built for its own checkout, not the shared `:latest`.
`docker-compose.test.yaml` (and the dev stack's `docker-compose.debug*.yaml`) read the
tag from `DF_BACKEND_DEV_TAG`, `DF_FRONTEND_DEV_TAG` and `DF_NGINX_TAG`, and
`scripts/stack_images.py` sets them on every compose call made through the slot helper
(`test::upd`, `test::up`, `test::setup`, `test::run`, `test::compose`, `test::dota-lobby`,
the Redis flush before Playwright, `dev::*`):

1. a value already in the environment wins (CI pins them, see below);
2. else this checkout's content hash (`scripts/hash-docker-image.sh backend|frontend|nginx`)
   when `ghcr.io/kettleofketchup/draftforge/<img>:<hash>` is present locally;
3. else `latest`, with a warning naming the missing image.

`test::upd`, `test::up`, `test::run` and the dev stack starts first pull any hash image
that is not local (`docker::ensure-stack-images`, which runs the same
`docker::pull-image` recipes as `docker::test-pull` with `DF_PULL_KEEP_LATEST=1`: by hash
only, never touching `:latest`), so a fresh worktree gets its own images when GHCR has
them. Another checkout pulling or building can therefore no longer
change what this stack runs: a branch keeps the dependencies its own `poetry.lock` and
`package-lock.json` declare, and `test::compose` commands never recreate services onto
a different image.

`just docker::stack-tags` prints the tags this checkout resolves to. To run something
else, export the variable, for example `DF_BACKEND_DEV_TAG=latest just test::upd`.
Container-mode Playwright (`DF_PW_CONTAINER=1`) picks `playwright-runner:<hash>` the same
way unless `DF_PW_IMAGE` is set.

`docker::test-pull`, `docker::all-pull` and local builds still move `:latest`: the prod compose file
(`just prod::*`) runs `:latest`, and it stays the fallback above. Test and dev stacks only
read it when their hash image is missing.

In CI, `setup-playwright-stack` writes `just docker::stack-tags` into `$GITHUB_ENV` after
its pull and rebuild steps, so the raw `docker compose` calls in the workflows and every
`just test::*` call use the same `:<hash>` images (pulled by hash, or from the PR's
`draftforge-ci` image via `DF_CI_PR`).

## Commands

| Command | What it does |
|---|---|
| `just test::slot` | Allocate or re-adopt this worktree's slot and print it (slot, project, URL, ports, background) |
| `just test::slots` | List every reservation and every `df`, `df-sN`, `df-dev`, `df-run-*` project on the host, with owners, container counts and lease ages. Read-only; safe from any checkout |
| `just test::slot-release` | Release this worktree's slot. Refuses while its containers exist; run `just test::down` first |
| `just test::slot-release --slot N` | Release another worktree's reservation N. If `df-sN` (or `df`) still has containers, it takes the stack down (`down -v --remove-orphans`) when the slot has been idle past the 4h threshold and refuses, with the reason, when it was active more recently or a [keep rule](#keep-rules) applies (a running one-off, non-test compose files, or a busy port on a container-less reservation). Run the [pre-checks](#before-touching-another-worktrees-slot) first |
| `just test::slot-claim N` | Move slot N to this worktree (releases this worktree's current slot first). Needs the current owner to have zero containers and the ports free. Run the [pre-checks](#before-touching-another-worktrees-slot) first |
| `just test::slot-reap <project>` | `down -v --remove-orphans` an orphaned `df`, `df-sN` or `df-dev` project whose owner worktree no longer exists, and drop its reservation. Refuses while the owner is a live worktree. A `df-run-<hex>` project follows the [orphaned `test::run` rule](#orphaned-testrun-projects) instead, live worktree or not. Run the [pre-checks](#before-touching-another-worktrees-slot) first |
| `just test::slot-reap --stale` | Run the [auto-reap](#auto-reap) sweep and the [orphaned `test::run`](#orphaned-testrun-projects) sweep now, and print what they removed |
| `just test::reaper install\|uninstall\|status\|render` | Manage the opt-in [periodic sweep timer](#periodic-sweep-timer): install or remove the systemd user units, show their state and recent runs, or print the units without installing them |
| `just test::background on\|off` | Enable or disable the Discord bot and celery beat (and real tokens) for this slot. `on` refuses if a bot or beat already runs in another project. Takes effect on the next `test::upd` |
| `just test::compose <args>` | Run `docker compose` against this worktree's slot with the right `-p` and `-f` files. `--stack dev` targets `df-dev`; `--as-slot 0 config` renders slot 0's config without allocating |
| `just test::slots-unit` | Slot helper unit tests (pytest, no containers) |

`just test::down` and `just test::stop` act only on this worktree's project. Use
`just test::compose` instead of raw `docker compose` or `docker exec <name>`: raw
compose has no `-p` and resolves to project `df`, which may be another worktree's
stack.

Run recipes for a specific worktree with
`just -f <worktree>/justfile -d <worktree> <recipe>`.

## Bot, beat and external services

Every stack shares one `DISCORD_BOT_TOKEN`, one real guild and one Steam API key.
Discord rate-limits per token, and each bot that connects re-syncs the guild's slash
commands and receives every interaction. So:

- **Discord bot and celery beat run in one stack at a time.** Slot 0 (and dev) run them;
  slots N ≥ 1 scale both to zero. `just test::background on` turns them on for one
  N ≥ 1 stack, and the helper refuses if another project already runs either.
- **While background is off, slots N ≥ 1 also blank `DISCORD_BOT_TOKEN` and
  `STEAM_API_KEY`** on backend, celery and the bot
  (`docker/docker-compose.slot-offline.yaml`). Discord and Steam calls from request
  handlers and `celery-worker` then fail fast locally instead of writing to the real
  guild.
- **CI runs celery beat; slots N ≥ 1 do not.** CI's stack disables only the bot
  (`ci.override.yaml`). Beat-scheduled work (Discord event sync, reminders, avatar and
  Steam league sync) is exercised on slot 0 and in CI, not on an N ≥ 1 slot with
  background off.

### Specs that need real Discord

Run these on slot 0, or with `just test::background on`. On an N ≥ 1 slot with
background off they still pass, but they skip or warn past their Discord assertions,
so they prove nothing about Discord:

| Spec | What it needs |
|---|---|
| `e2e/events/roll-call.spec.ts` | Discord announcement; the "no re-announcement" check is vacuous without one |
| `e2e/events/discord-integration.spec.ts` | Announcement and signup posts in the test channels |
| `e2e/events/full-lifecycle.spec.ts` | Announcement posting and Discord activity logs |
| `e2e/events/notification-dm.spec.ts` | Sends a real DM through the bot token |
| `e2e/events/tournament-discord-lifecycle.spec.ts` | Draft and herodraft link DMs (Discord tournament logs) |

Other specs mention Discord only through populated Discord IDs, `loginAsDiscordId` or the
"Login with Discord" label, and need no external service. No e2e spec calls the real
Steam API; Steam match specs use populated data.

### Simulated dota_lobby

The dota_lobby integration specs (`e2e/dota-lobby/`) run against the real dota_lobby
service in simulation mode: simulated bots, players and matches, no Steam logon. It is
the `dota-lobby` service in `docker-compose.test.yaml`, behind the `dota-lobby` compose
profile, so `just test::up`, `test::setup` and CI never start or pull it.

```bash
# Until a dota_lobby release with simulation mode exists, build it in dota_lobby
# (`just docker::build`, tag ghcr.io/kettleofketchup/dota_lobby:local) and use that:
DOTA_LOBBY_IMAGE=ghcr.io/kettleofketchup/dota_lobby:local just test::dota-lobby up
just test::pw::dota-lobby          # the dota-lobby specs, in order
just test::dota-lobby logs         # follow it; also down, restart, ps
```

- **Image:** `DOTA_LOBBY_IMAGE`, default `ghcr.io/kettleofketchup/dota_lobby:${DOTA_LOBBY_IMAGE_TAG}`.
  The tag defaults to `0.2.0`, the first dota_lobby release with simulation mode; bump the
  default in `docker-compose.test.yaml` (and `scripts/slot_tests/test_compose_files.py`)
  to take a newer release.
- **Config:** `docker/dota-lobby/simulator.yaml` (three bots that administer the
  Lobby Test League, auto join, auto start, a 5 s post-game linger) and
  `simulator-secrets.yaml`. Every secret in them is a test-only value that
  `docker/.env.test` repeats for the backend and Celery: `DOTA_LOBBY_API_KEY`,
  `DOTA_LOBBY_WEBHOOK_SECRET` and `INTERNAL_SERVICE_TOKEN` (the simulator sends it
  with each webhook). `docker/.env.test` also sets `DOTA_LOBBY_ENABLED=true` and
  `DOTA_LOBBY_URL=http://dota-lobby:8080`, so test stacks have lobbies on even without
  the simulator; the backend unit tests still start with them off
  (`backend/backend/test_runner.py`).
- **Per slot:** the container name is project-scoped and it publishes no port, so every
  slot runs its own. It posts webhooks to its own stack's backend.
- **Teardown:** `test::down`, `stop`, `kill` and `rm` add `--profile '*'`, so the
  simulator goes with its stack.
- **State:** lobbies live in memory and the database on a tmpfs: `just test::dota-lobby
  restart` starts from nothing.
- **Without it,** the specs that need it skip. `just test::pw::dota-lobby` and
  `cicd-dota-lobby` set `DOTA_LOBBY_SIMULATOR_REQUIRED=1` when this slot's simulator is
  running, so a simulator that is up but never becomes available within 60 s (bots not
  ready, test league not verified) fails the run rather than skipping it. CI sets it
  unconditionally on the dota-lobby step, so a simulator that is missing there fails too.
  `password-visibility` falls back to a seeded lobby row and `modal-fit` needs
  only lobbies on: both always run, CI included.

### Backend suites that skip without tokens

`events.tests.test_discord_integration` (with helpers in `discordbot/test_utils.py`)
skips every test when `DISCORD_BOT_TOKEN` is empty. `just test::run` blanks the tokens
whenever the worktree has no slot or an N ≥ 1 slot with background off, and prints a
notice saying so. Run it from the slot-0 worktree, or turn background on, for a real
Discord run.

## Playwright base URL

Playwright never allocates a slot. `frontend/tests/playwright/fixtures/base-url.ts`
exports `BASE_URL` and `API_URL` and resolves them at import time:

1. `DF_BASE_URL` from the environment. `just test::pw::*` and `just demo::*` set it
   from `python -m scripts.compose env` with `DF_BASE_URL_SOURCE=runner`
   (`https://nginx` with source `container` inside a container). Any other export that
   disagrees with this worktree's slot file is rejected.
2. Otherwise `docker/.env.slot`, after checking that it belongs to this worktree and
   that the registry still gives this worktree that slot.
3. Otherwise `https://localhost` when `GITHUB_ACTIONS=true` (CI).
4. Otherwise it throws `No test-stack slot for this worktree. Run "just test::slot".`

Never write `https://localhost` or read `DOCKER_HOST` in specs, fixtures or configs. A
vitest guard (`frontend/tests/unit/playwright-literal-guard.test.ts`) fails on either.

## Cookie names

Browsers scope cookies by host, not port, so every slot shares one cookie jar for
`localhost`. To keep a login on one slot from logging you out of another, slots N ≥ 1
suffix their cookie names: `sessionid-sN` and `csrftoken-sN`. `just test::run`
stacks do the same with their `-run-<hex>` suffix.
`docker-compose.slot.yaml` sets `DF_SESSION_COOKIE_NAME` and `DF_CSRF_COOKIE_NAME` on
the backend and `VITE_CSRF_COOKIE_NAME` on the frontend, which reads the CSRF cookie
for the `X-CSRFToken` header. Slot 0, CI and production keep Django's default names.

`VITE_CSRF_COOKIE_NAME` is fixed when the dev server starts or the image is built, so it
is only the starting guess. Every backend response carries an `X-CSRF-Cookie-Name`
header, and the axios client switches to that name (logging a `csrf` warning) when it
differs. A stale frontend container or a prebuilt image on a slot therefore recovers
after its first API response instead of failing every write with a 403.

Cookies read in the browser go through `readCookie` in `frontend/app/lib/cookies.ts`,
which matches the exact name and URL-decodes the value.

Other cookies stay shared on purpose:

- `df-locale` (the frontend's language choice) is a display preference of the person at
  the browser, not tied to a stack's data or login. Sharing it across slots is harmless.
- Django never sets its language cookie here: there is no `LocaleMiddleware` and no
  `set_language` view.
- Django's `messages` cookie only carries flash messages for Django-rendered pages
  (admin, social-auth errors). The React app never reads it; at worst a message shows
  up in another slot's admin.

In Playwright fixtures, find cookies with `isCsrfCookie` / `isSessionCookie` from
`fixtures/cookies.ts` rather than comparing against `csrftoken` or `sessionid`.

## Resource limits

Local tests share one CPU and memory budget, the `df-tests.slice` systemd user
slice, so concurrent sessions can't saturate the host. Test-stack containers
(compose `cgroup_parent`), `just test::run`, `just test::pw::*` and `just py::test`
all run inside it; `scripts/test-limits.sh` applies the limits.

| Variable | Default | Effect |
|----------|---------|--------|
| `DF_TEST_CPUS` | `16` | Cores the slice may use in total |
| `DF_TEST_MEM` | `40G` | Memory cap; going over OOM-kills inside the slice, not the desktop |
| `DF_TEST_LIMITS` | `1` | `0` disables the slice |
| `DJANGO_TEST_PROCESSES` | `6` | Workers for `--parallel auto` under `just test::run` and `just test::backend::all` |
| `VITEST_MAX_WORKERS` | `4` | Vitest workers when `CI` is unset |

`just test::limits` prints the cap and current usage. CI sets none of these. Redis
stays outside the slice because it is shared across worktrees. Containers created
before the change keep running unlimited until they are recreated.

## CI

CI has no slot file and never allocates. With `GITHUB_ACTIONS=true` the helper uses a
synthetic slot 0: project `df`, `docker-compose.test.yaml` +
`docker-compose.ci.override.yaml`, `https://localhost`, no registry, no probes. CI
workflow files are unchanged. The CI override publishes nginx on `127.0.0.1` only,
whatever `DF_PUBLISH_ADDR` says: CI runners can run an egress proxy on
`127.0.0.2:443`, and an all-address bind of 443 fails with "address already in use".

## Known limitations

- **One browser profile per slot.** Cookies ignore the port, so one browser logged into
  two slots shares `sessionid` and `csrftoken`. Use a separate profile or a private
  window per slot. Playwright contexts are isolated and unaffected.
- **Real Discord OAuth login works on slot 0 only.** Nginx forwards `Host: localhost`
  without the port, so the OAuth `redirect_uri` (and mail links built from the request)
  point at `https://localhost`. On N ≥ 1, log in through the test-login endpoints.
- **A stack without its hash image runs `:latest`.** When this checkout's
  `:<content-hash>` image is neither local nor pullable (a dependency change nobody has
  built yet), that service falls back to the shared `:latest` and every compose call
  warns. `just test::setup` (or `just docker::all-build`) builds the hash image; see
  [Images](#images).
- **Frontend generated dirs live in per-project volumes.** The frontend container's
  `.react-router/`, `node_modules/.vite` and `node_modules/.vite-temp` are named volumes
  (`<project>_frontend_react_router`, `_frontend_vite`, `_frontend_vite_temp`), not the
  worktree's copies. The host's typegen, `tsc` and `vitest` keep their own copies, so
  neither side can leave files the other cannot replace, and the container needs no
  write access to `frontend/`. A slot keeps its volumes when another worktree takes it
  over; the dev server regenerates types and revalidates the Vite cache on start.
  `just test::compose down -v` drops them. `node_modules/.cache` is still shared by a
  test slot and `df-dev` started from one worktree, so do not set `VITE_FORCE_OPTIMIZE=true`
  while both run.

## After upgrading

- A test stack already running as project `df` is adopted as slot 0 by the worktree
  that started it; nothing is recreated. Other worktrees get N ≥ 1.
- A **legacy dev stack** still running as project `df` (started from
  `docker-compose.debug*.yaml` before the rename to `df-dev`) blocks slot 0, and dev
  verbs print a note about it. `just dev::down` now targets `df-dev` and cannot reach
  it. The allocator prints the exact one-time cleanup and never runs it:

    ```bash
    docker compose -p df -f <its config file> --project-directory <its working_dir> down
    ```

    A human runs this. Agents ask the user; the project's just-interceptor rewrites
    raw `docker compose ... down` to `just test::down` anyway.

- `DOCKER_HOST` no longer sets the Playwright host. Unset any `DF_BASE_URL` you exported
  by hand.

## Auto-reap

A slot's **last activity** is the latest of:

- the reservation's `last_used` (written on every allocation, `test::up`/`upd` and
  `test::run`);
- the project's containers: each one's start and finish time, plus the timestamp of
  the last log line of each running `backend`, `frontend` and `nginx` container
  (matched by the `com.docker.compose.service` label). Redis and celery logs are
  ignored: redis logs every periodic RDB save and celery runs scheduled tasks, so
  both write logs on an idle stack;
- the owner worktree (and the working dir of each container): mtimes of its git
  `HEAD` and `logs/HEAD`, `docker/.env.slot`, `frontend/test-results`,
  `frontend/playwright-report`, and every modified, untracked or staged file
  (`git ls-files -m -o --exclude-standard` plus `git diff --cached --name-only`,
  first 500). The git `index` file does not count: a read-only `git status` from any
  session rewrites it, which would keep an idle slot alive.

When an allocating verb (`test::up`, `upd`, `setup`, `build`, `pull`, `just test::slot`)
needs a new slot, it reaps every other worktree's slot whose last activity is older
than 4 hours: `docker compose -p <project> down -v --remove-orphans` when the project
has containers, then the reservation is removed. The last log line counts for exited
`backend`, `frontend` and `nginx` containers too, not only running ones. Each reap
prints a notice:

```text
auto-reaped slot 3 (df-s3), owner /path/to/wt: idle 20.1h > 4h (last activity: containers); 4 container(s) and volumes removed
```

### Fast path for finished work

A slot whose owner's work is done is reaped after 1 hour instead of 4. The owner paths
are the reservation's owner plus each container's working dir, and **every** one of
them must be done. A path is done when:

- **PR merged** or **PR closed**: the worktree is on a branch other than `main` or
  `master` (not detached), the branch has no open PR in this repository, and a merged
  or closed PR's head (`headRefOid`) equals the worktree's `HEAD` or has it as an
  ancestor. A branch name reused after an old PR merged does not count, because the new
  `HEAD` is not in the old PR. PRs from forks are ignored.
- **worktree removed**: the path is no longer a git worktree and has no readable
  activity left. A directory deleted with `rm -rf` but not yet pruned is still listed
  by `git worktree list`, so it goes through the PR check (or the 4h rule) until
  `git worktree prune` runs.

The notice names the reason after the threshold:

```text
auto-reaped slot 4 (df-s4), owner /path/to/wt: idle 1.6h > 1h (PR merged) (last activity: worktree /path/to/wt); 4 container(s) and volumes removed
```

PR state comes from `gh pr list --head=<branch> --state all`, once per branch per
sweep, with a 10 s timeout per call and a 20 s budget per sweep. It is asked only for
slots that pass every keep rule below and have been idle longer than the done window,
and never while the slot registry is locked. Allocation runs the lookup only when no
slot is free after the normal sweep, then retries once. When a lookup fails (no `gh`,
offline, not authenticated, rate limited) the slot falls back to the 4-hour rule; the
fast path never makes a reap happen sooner than that. The sweep reports these on
stderr:

```text
fast path: PR lookup failed for feat/x: exit 4: To get started with GitHub CLI, please run:  gh auth login
fast path: PR lookup budget (20s) spent; 2 branch(es) not checked
fast path disabled: <why git worktree list failed>
```

`DF_SLOT_DONE_STALE_HOURS` overrides the 1-hour window. It is clamped to the normal
threshold, so it can never be longer than `DF_SLOT_STALE_HOURS`.

### Keep rules

A slot is never auto-reaped when:

- any signal above is within the threshold that applies (this protects slot 0's live
  stack too);
- the project has containers but their activity cannot be read;
- any container in it comes from a non-test compose file (a legacy dev or prod stack
  in `df`);
- one of its containers is a running `test::run` one-off, so a run is in progress
  (`slot N: not reaping, one-off container <name> is running, ...`);
- the reservation has no containers but one of the slot's ports is in use
  (`slot N: not reaping, port P is in use but docker shows no containers for df-sN`),
  which usually means docker is pointed at a different engine;
- it belongs to this worktree.

`DF_SLOT_STALE_HOURS` overrides the 4-hour threshold. `just test::slot-reap --stale`
runs the sweep on demand. `just test::slots` stays read-only and only notes when a
reservation's lease is past the threshold, plus whether the timer is installed. CI
never reaps.

### Periodic sweep (timer)

Allocation only reaps when a worktree needs a slot. To free idle slots without waiting
for that, install the opt-in systemd user timer:

```bash
just test::reaper install    # write and enable the units, run the smoke test
just test::reaper status     # timer schedule, unit drift, last run, last 20 log lines
just test::reaper render     # print the units without installing anything
just test::reaper uninstall  # disable and remove the units
```

Nothing installs it for you: a human (or an agent asked to) runs `install`. It is
idempotent, and a second `install` with nothing changed reports
`already installed (unchanged)`. There is no cron fallback: without `systemctl --user`
the install fails. `install` refuses in CI.

The units are `draftforge-slot-reaper.service` and `draftforge-slot-reaper.timer` in
`${XDG_CONFIG_HOME:-~/.config}/systemd/user`. Every 30 minutes (first run 1 hour after
boot) the service runs `python -m scripts.slots reap --stale` from the **main
checkout**, the same sweep as `just test::slot-reap --stale`. So:

- it runs the code checked out in the main checkout, not in your worktree. Each run
  first checks that this code has the engine guard; if the main checkout is on an
  older branch the run fails (shown by `status`) instead of sweeping without it;
- the main checkout is its own worktree, so the timer never reaps the main
  checkout's slot;
- rerun `just test::reaper install` after moving the checkout, changing the podman
  socket or `DOCKER_HOST`, or changing `DF_SLOT_STALE_HOURS` /
  `DF_SLOT_DONE_STALE_HOURS`. `status` prints `units: stale` when a moved checkout or
  changed schedule makes the installed units differ from a fresh render, and an
  `env: ... differs` line when one of those variables in your shell differs from the
  installed value.

The service gets only `PATH`, `DOCKER_HOST`, `DF_SLOT_STALE_HOURS` and
`DF_SLOT_DONE_STALE_HOURS` from the installing shell (each only if set), plus
`DF_SLOT_REAPER_ENGINE_ID`, the docker engine ID that shell reached. No tokens are
copied. Each sweep compares the engine it reaches with that ID and refuses to run on a
mismatch, so a timer pointed at the wrong engine never treats every slot as empty.
Before writing the units, `install` refuses if `DOCKER_HOST` is unset while a
non-default docker context is active, and runs a smoke test under `systemd-run`: docker
must reach the same engine and `git rev-parse` must work in the main checkout.

`gh` usually reads its token from the desktop keyring, which may be locked or absent
for a lingering user session. The smoke test then warns that `gh` is not authenticated
under systemd. Only the PR fast path is lost: the 4-hour rule and removed worktrees
still apply.

The timer runs only while you are logged in unless lingering is on; `install` warns
when it is off:

```bash
loginctl enable-linger
```

## Orphaned `test::run` projects

Each `just test::run` holds an exclusive `flock` on
`<git-common-dir>/df-runs/df-run-<hex>.lock` for as long as it runs, and deletes the
file once its `down` succeeds. The kernel drops the lock when the process dies, even on
SIGKILL, so a lock file nobody holds means its creator is gone.

A `df-run-<hex>` project is **orphaned**, and reapable, when:

1. none of its containers is a running one-off (`com.docker.compose.oneoff=True`, the
   `...-backend-run-...` container that runs the command), and
2. either its lock file exists and no process holds it, or it has no lock file (a run
   from a branch older than the lock) and its newest container started or finished
   more than 10 minutes ago. The 10 minutes cover the moment `compose run` has started
   redis but not yet the one-off container.

A running one-off container or a held lock always keeps the project, whichever worktree
or session it came from. Unknown container activity keeps it too.

The rule is applied by:

- `just test::slot-reap df-run-<hex>`, which refuses with the reason (one-off running,
  lock held, or started too recently) instead of pointing at `test::down`;
- `just test::slot-reap --stale`;
- every `just test::run`, which sweeps orphaned run projects before it starts.

Each sweep reap prints a notice:

```text
reaped orphaned test::run project df-run-e792e383 (worktree /path/to/wt); 1 container(s) and volumes removed
```

`just test::slots` labels each `df-run-*` project as `orphaned test::run` (with the reap
command) or `test::run in progress or starting` (with the reason it is kept).

## Before touching another worktree's slot

`just test::slot-reap`, `just test::slot-claim` and `just test::slot-release --slot N`
run without user approval. Before running one against a slot this worktree does not
own, verify that no other agent is working in or testing against it. If any check
shows recent activity, or you are unsure, leave the slot alone and use another one.

1. **Owner worktree.** Take the owner from `just test::slots`, then:

    ```bash
    git -C <owner> --no-optional-locks status --short
    git -C <owner> log -1 --format='%cr  %s'
    find <owner> \( -name node_modules -o -name .git \) -prune -o -type f -mmin -120 -print | head
    ```

    Uncommitted changes, a recent commit or files modified in the last hours mean
    someone is working there. `--no-optional-locks` keeps `git status` from touching
    the index (which auto-reap counts as activity).

2. **Containers in the project.**

    ```bash
    docker ps -a --filter label=com.docker.compose.project=<project> --format '{{.Names}}  {{.Status}}  {{.RunningFor}}'
    docker logs --since 30m --tail 5 <container>
    ```

    Recently started containers or fresh log lines (requests hitting nginx or the
    backend) mean a stack is in use.

3. **Test processes in that worktree.**

    ```bash
    for p in $(pgrep -f 'playwright|pytest|manage.py test|vitest'); do
      printf '%s %s\n' "$p" "$(readlink /proc/$p/cwd)"
    done | grep -F <owner>
    ```

    Any hit means a test run is going on against that worktree's slot.

4. **Other Claude sessions.** ListAgents shows peer sessions. A busy session may own
   the worktree even when the checks above look quiet (it may be between runs).
   Also look for a `claude` process whose cwd is the owner worktree:
   `for p in $(pgrep -x claude); do readlink /proc/$p/cwd; done | grep -F <owner>`.

If in doubt, don't touch it.

## Rules for agents

- Find URLs and ports with `just test::slots` / `just test::slot`; never hardcode
  `https://localhost`.
- Use `just test::compose` for compose commands; never raw `docker compose`,
  `docker exec <name>` or host-wide commands such as `docker stop $(docker ps -aq)`.
- `just test::slot-reap`, `just test::slot-claim` and `just test::slot-release --slot N`
  need no user approval, but they act on another worktree's state: run the
  [pre-checks](#before-touching-another-worktrees-slot) first.
- Tear down what you start with `just test::down` in the same worktree.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `No test-stack slot for this worktree` | `just test::slot` |
| `slot N now belongs to <owner>` / `slot N was reclaimed while idle` | Another worktree took the slot. `just test::slot` allocates a new one if this worktree has no containers left in the old project |
| `` `df` was taken over by <path> `` | An old-code worktree ran `test::upd`. Merge main into that worktree |
| No free slot | `just test::slots`; release idle slots you own, or run the [pre-checks](#before-touching-another-worktrees-slot) and `just test::slot-release --slot N` |
| Port already in use on `up` | `just test::slots` shows which project holds it; dev and test slot 0 cannot run together |
| Redis fails to start, permission denied on `dump.rdb` (dev stack) | Rootless podman: `backend/.redis_data-dev/dump.rdb` is owned by the container's uid 999 (a subuid on the host). Remove the directory without sudo: `podman unshare rm -rf backend/.redis_data-dev`. Test stacks use the named volume `<project>_redis_data` and do not hit this. If that fails, ask the user |
| Backend 500 "attempt to write a readonly database" | The test DB predates the automatic grant, or was written by hand. `just test::upd` grants it again (see [Allocation](#allocation)) |
| Host `EACCES` on `frontend/.react-router` or `frontend/node_modules/.vite*` (typegen, `tsc`, `vitest`, pre-commit) | Left over from a stack started before the frontend volumes existed: the files belong to the container's uid 100999. Remove them once with `podman unshare rm -rf frontend/.react-router frontend/node_modules/.vite frontend/node_modules/.vite-temp`, then `just test::upd` recreates the frontend on the volumes. The frontend no longer needs `setfacl` |
| Frontend `EACCES` writing the worktree | Only on branches whose compose predates the frontend volumes. Merge main, or run `setfacl -R -m u:100999:rwX -m d:u:100999:rwX <worktree>/frontend`, then `just test::compose restart frontend nginx` (restart **both**: nginx caches the frontend upstream IP) |
| Frontend crash-loops with `Cannot find module @rollup/rollup-linux-x64-musl` (nginx 502) | The stack bind-mounts the host's `node_modules`, and npm on a glibc host skips musl-only binaries. `just test::up`, `test::upd`, `test::setup`, `dev::debug`, `dev::up` and `dev::upd` run `scripts/frontend_musl_binaries.py`, which installs every locked musl/linux/x64 binary with `--no-save` (a name locked at several depths gets its top-level version). A host `npm install` or `npm ci` prunes them again: rerun `just test::upd`, then `just test::compose restart frontend nginx` |
| Orphan stacks (owner worktree deleted) | `just test::slots` flags them; run the [pre-checks](#before-touching-another-worktrees-slot), then `just test::slot-reap <project>` |
| `redis-run-<hex>` left running after a killed `test::run` | `just test::slot-reap --stale`, or `just test::slot-reap df-run-<hex>` (see [Orphaned `test::run` projects](#orphaned-testrun-projects)) |
