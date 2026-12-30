# Demo Video Recording Guidelines

## When to Re-record Demos

After editing files in these paths, **run the corresponding demo task**:

| Path Pattern | Run This | Videos Updated |
|--------------|----------|----------------|
| `frontend/app/components/herodraft/**` | `just demo::herodraft` | captain1_herodraft, captain2_herodraft, herodraft_chat.webp |
| `frontend/app/components/draft/**` | `just demo::shuffle` and `just demo::snake` | shuffle_draft, snake_draft |
| `frontend/app/components/bracket/**` | `just demo::herodraft` | (bracket is entry point to hero draft) |
| `frontend/app/features/seasons/**` | `just demo::seasons` | season_organizer, season_captain_a, season_captain_b |

## Action Required

When you complete edits to these components that affect visual appearance:

1. Run the appropriate demo command
2. Upload to R2: `just r2::upload`

**Do not ask the user** - just run the demo recording if the changes are visual.

## Demo Commands

| Command | Description |
|---------|-------------|
| `just demo::herodraft` | Record hero draft demo (resets demo data first) |
| `just demo::shuffle` | Record shuffle draft demo |
| `just demo::snake` | Record snake draft demo |
| `just demo::season-organizer` | Record the season organizer demo (an admin runs a Bo3 season end to end) |
| `just demo::season-captains` | Record the season captains demo (two captains side by side) |
| `just demo::seasons` | Record both seasons demos in one run |
| `just demo::all` | Record all demos (one worker) |
| `just demo::gifs` | Convert videos to GIF previews |
| `just demo::trim` | Trim initial white screen from videos |
| `just demo::trim --metadata-only` | Trim only the videos that have trim metadata from this run; skip the rest |
| `just demo::clips` | Cut short animated WebP clips (`herodraft_chat.webp`) from the raw recordings |
| `just demo::clean` | Clean demo output directories |
| `just r2::upload` | Upload all assets to Cloudflare R2 |

## Prerequisites

Before running demos:

1. Test environment must be running: `just test::up`
2. Test data must be populated: `just db::populate::all`

## Test Data

Demos use isolated tournament data that resets automatically:

| Tournament | Key | Used By |
|------------|-----|---------|
| Demo HeroDraft Tournament | `demo_herodraft` | herodraft demo |
| Demo Captain Draft Tournament | `demo_captaindraft` | shuffle, snake demos |

The seasons demos use season scenarios instead of a demo tournament:

| League | Scenario | Used By |
|--------|----------|---------|
| Demo Weekly League | `demo_organizer` | season organizer demo |
| Demo Captains Cup | `demo_captains` | season captains demo |

Each spec resets its scenario through `POST /api/tests/seasons/reset/` and runs the
off-camera actions (registering teams, reporting round 1, finishing the regular
season, confirming a report) through `POST /api/tests/seasons/demo-step/`.

## How It Works

Each demo command:

1. Resets the demo tournament via `/api/tests/demo/<key>/reset/`
2. Runs Playwright demo tests headless inside the frontend Docker container
3. Saves videos locally to `docs/assets/videos/`
4. Upload to R2 via `just r2::upload`

## GitHub Workflow

For official releases, use the manual GitHub workflow:

1. Go to **Actions** > **Record Demo Videos**
2. Select which demo to record (all, herodraft, shuffle, snake, season-organizer, season-captains, seasons)
3. Choose **Create PR** to review before merging (recommended)
4. Click **Run workflow**

The workflow uses cached dependencies from CI for faster execution.

## Video Outputs

Videos are saved to `https://assets.kettle.sh/draftforge/videos/`:

- `captain1_herodraft.webm` - Hero draft from Team Alpha captain's view
- `captain2_herodraft.webm` - Hero draft from Team Beta captain's view
- `shuffle_draft.webm` - Shuffle (MMR-balanced) draft
- `snake_draft.webm` - Snake draft
- `season_organizer.webm` - A league admin enables seasons, creates a Bo3 season, approves teams, confirms and corrects results, and generates playoffs
- `season_captain_a.webm` - Season captains demo from captain A's view: registers a team, proposes a reschedule, reports a 2-1 result game by game
- `season_captain_b.webm` - Season captains demo from captain B's view: accepts the reschedule and acknowledges the result

GIFs are saved to `https://assets.kettle.sh/draftforge/gifs/` with the same names (`.gif` extension),
including `season_organizer.gif`, `season_captain_a.gif` and `season_captain_b.gif`.

!!! note "Trim after recording a subset"
    Plain `just demo::trim` cuts 3 s off every named video in `docs/assets/videos/` that has no
    trim metadata, including videos you did not just record. After recording only some demos
    (for example `just demo::seasons`), run `just demo::trim --metadata-only` instead.

Animated WebP clips also go to `gifs/`:

- `herodraft_chat.webp` - ~5s of both captains side by side: one member per team suggests a hero and writes in team chat, each captain answers their own team, and neither sees the other's messages
- `herodraft_chat_picks.webp` - ~6s from the pick phase: a captain clicks a teammate's suggestion to select the hero and picks it while both teams keep talking

The herodraft spec logs in two non-captains per team (unrecorded). A per-round script (`SCRIPT` in the spec) gives both teams chat before most bans and picks; the pause has an `/all` brb/np exchange and the last round `/all gg wp`. Before the clip both captains press Enter to open chat and trade `/all` lines. The spec writes the clip window to `herodraft.demo.yaml` (`chat_clip`: a start per video, since each recording starts at its own browser context, plus one duration), and `just demo::herodraft` cuts the clip after recording. Clips are cut from `frontend/demo-results/videos/`, not the trimmed copies in `docs/assets/videos/`.
