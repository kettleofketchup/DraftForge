# Draftforge

A tournament management platform for Dota 2 gaming communities.

**Website:** [df.events](https://df.events)

**Documentation:** [kettleofketchup.github.io/DraftForge](https://kettleofketchup.github.io/DraftForge/)

## Table of Contents

- [Features](#features)
- [Tech Stack](#tech-stack)
- [Quick Start](#quick-start)
- [Screenshots](#screenshots)
- [Demo Videos](#demo-videos)
- [Development](#development)
- [License](#license)

## Features

| Status | Feature | Description |
|:------:|---------|-------------|
| :white_check_mark: | [Tournament Brackets](https://kettleofketchup.github.io/DraftForge/features/bracket/) | Single/double elimination and round-robin with automatic bracket generation |
| :white_check_mark: | [Team Draft System](https://kettleofketchup.github.io/DraftForge/features/draft/) | Snake, Normal, and Shuffle draft modes balanced by MMR for 40+ player drafts |
| :white_check_mark: | [Hero Draft](https://kettleofketchup.github.io/DraftForge/features/herodraft/) | Real-time Captains Mode hero picking with spectator view, timers, and pick/ban tracking |
| :white_check_mark: | Match Tracking | Steam API integration for match statistics |
| :white_check_mark: | [Telemetry](https://kettleofketchup.github.io/DraftForge/dev/telemetry/) | Structured logging with structlog and optional OpenTelemetry tracing |
| :white_check_mark: | [CSV Import](https://kettleofketchup.github.io/DraftForge/features/planned/csv-import/) | Bulk-add users via CSV upload with conflict detection and team assignment |
| :soon: | [Team Management](https://kettleofketchup.github.io/DraftForge/features/planned/team-management/) | Create and manage rosters, track player stats, and coordinate with Discord |
| :soon: | [League System](https://kettleofketchup.github.io/DraftForge/features/planned/league-rating/) | Season-based competitive leagues with ELO ratings and standings |
| :soon: | [Discord Integration](https://kettleofketchup.github.io/DraftForge/features/planned/discord-integration/) | Server syncing for rosters and tournament announcements |
| :soon: | [Auction Draft](https://kettleofketchup.github.io/DraftForge/features/planned/auction-house/) | Captain nomination bidding with salary caps and real-time WebSocket auctions |

## Tech Stack

| Layer | Technologies |
|-------|--------------|
| Frontend | React 19, TypeScript, Vite, TailwindCSS, Radix UI |
| Backend | Django 5, Django REST Framework, Daphne (WebSockets), Celery (distributed task workers) |
| Infrastructure | Docker, Nginx, Redis (caching) |
| Observability | Sentry (error tracking & session replay), structlog, OpenTelemetry (opt-in) |
| Auth | Discord OAuth, authenticated WebSockets |

```mermaid
graph LR
    Client([Browser]) -->|HTTPS| Nginx

    subgraph Backend
        Django[Django]
    end

    subgraph Frontend
        React[React]
    end

    Nginx -->|/api/| Backend
    Nginx -->|/*| Frontend

    subgraph Data
        Redis[(Redis)]
        DB[(SQLite / Postgres)]
    end

    subgraph Workers
        Celery[Celery]
        DiscordBot[Discord Bot]
    end

    Backend --> Data
    Backend -.->|tasks| Workers

    subgraph Observability
        Sentry[Sentry]
        OTel[OpenTelemetry]
    end

    Backend --> Observability
    Frontend --> Observability
```

## Quick Start

**Run everything locally with populated test data:**

```bash
git clone https://github.com/kettleofketchup/draftforge.git
cd draftforge
./dev              # Install just, create venv, install deps
poetry install     # Install Python dependencies
just test::setup   # Build images, migrate, populate test data, start stack
```

Open the URL that `just test::slot` prints when ready: `https://localhost` for the
first worktree (slot 0), `https://localhost:1N443` for slot N. Each git worktree gets
its own test stack; see `docs/development/test-stack-slots.md`.

## Screenshots

| Home | Tournaments | Tournament Detail | Bracket |
|------|-------------|-------------------|---------|
| ![Home](https://assets.kettle.sh/draftforge/site_snapshots/home.png) | ![Tournaments](https://assets.kettle.sh/draftforge/site_snapshots/tournaments.png) | ![Tournament](https://assets.kettle.sh/draftforge/site_snapshots/tournament.png) | ![Bracket](https://assets.kettle.sh/draftforge/site_snapshots/bracket.png) |

## Demo Videos

Automated demo recordings are available for key features:

| Captain 1 - HeroDraft | Captain 2 - HeroDraft |
|-----------------------|-----------------------|
| ![Captain 1](https://assets.kettle.sh/draftforge/gifs/captain1_herodraft.gif) | ![Captain 2](https://assets.kettle.sh/draftforge/gifs/captain2_herodraft.gif) |
| [Full Video](https://assets.kettle.sh/draftforge/videos/captain1_herodraft.webm) | [Full Video](https://assets.kettle.sh/draftforge/videos/captain2_herodraft.webm) |

**Team chat:** each team talks and suggests picks/bans in its own chat; the other captain never sees it. Captains press Enter to open chat and use `/all` to talk to everyone.

![HeroDraft team chat, both captains side by side](https://assets.kettle.sh/draftforge/gifs/herodraft_chat.webp)

| Shuffle Draft | Snake Draft |
|---------------|-------------|
| ![Shuffle Draft](https://assets.kettle.sh/draftforge/gifs/shuffle_draft.gif) | ![Snake Draft](https://assets.kettle.sh/draftforge/gifs/snake_draft.gif) |
| [Full Video](https://assets.kettle.sh/draftforge/videos/shuffle_draft.webm) | [Full Video](https://assets.kettle.sh/draftforge/videos/snake_draft.webm) |

| CSV Import |
|------------|
| ![CSV Import](https://assets.kettle.sh/draftforge/gifs/csv_import.gif) |
| [Full Video](https://assets.kettle.sh/draftforge/videos/csv_import.webm) |

### Generate Demos Locally

```bash
# Record all demos and generate GIFs
just demo::quick

# Or record individually
just demo::shuffle     # Shuffle draft
just demo::snake       # Snake draft
just demo::herodraft   # Hero draft with bracket
just demo::csv         # CSV import with bracket
```

Full videos: `https://assets.kettle.sh/draftforge/videos/` | GIF previews: `https://assets.kettle.sh/draftforge/gifs/`

## Development

Full development documentation is available at [kettleofketchup.github.io/DraftForge](https://kettleofketchup.github.io/DraftForge/), including:

- [Installation Guide](https://kettleofketchup.github.io/DraftForge/getting-started/installation/)
- [Quick Start](https://kettleofketchup.github.io/DraftForge/getting-started/quick-start/)
- [Architecture Overview](https://kettleofketchup.github.io/DraftForge/architecture/overview/)
- [API Reference](https://kettleofketchup.github.io/DraftForge/api/endpoints/)
- [Draft System](https://kettleofketchup.github.io/DraftForge/features/draft/)
- [Hero Draft](https://kettleofketchup.github.io/DraftForge/features/herodraft/)
- [Telemetry](https://kettleofketchup.github.io/DraftForge/dev/telemetry/)

## License

DraftForge is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE).
See [NOTICE](NOTICE) for the required copyright notice. This is a noncommercial
license, not an open-source license.

Noncommercial use and the other purposes expressly permitted by the license are
allowed. Commercial use outside those permitted purposes, including operating
commercial paid tournaments or selling hosted access to DraftForge, requires a
separate commercial license from the copyright holder. Contact the repository
owner to discuss commercial licensing.

Charging an entry fee, receiving sponsorship, or awarding prizes does not by
itself determine whether an event is permitted. The full license controls,
including its permissions for specified noncommercial organizations regardless
of funding. This summary does not add restrictions to the license.

This change applies to this version and subsequent versions unless otherwise
specified. It does not revoke GPLv3 rights granted for previously released
copies. Third-party dependencies and assets retain their respective licenses.
