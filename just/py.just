# Python/Django commands (run in backend/ with the project venv)

set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

root := clean(source_directory() / "..")
backend := root / "backend"
python := env("DF_JUST_PYTHON", root / ".venv/bin/python")
py := "cd " + quote(backend) + " && " + quote(python)
nocache := "cd " + quote(backend) + " && DISABLE_CACHE=true " + quote(python)

[group('py')]
manage *args:
    {{py}} manage.py "$@"

[group('py')]
migrate *args:
    {{nocache}} manage.py migrate "$@"

[group('py')]
makemigrations *args:
    {{py}} manage.py makemigrations "$@"

[group('py')]
shell:
    {{nocache}} manage.py shell

[group('py')]
runserver *args:
    {{py}} manage.py runserver "$@"

[group('py')]
run *args:
    {{py}} "$@"

# Run a Python script with Django configured (auto-sets DJANGO_SETTINGS_MODULE, DISABLE_CACHE, PYTHONPATH)
[group('py')]
script *args:
    cd {{quote(backend)}} && PYTHONPATH={{quote(backend)}} DJANGO_SETTINGS_MODULE=backend.settings DISABLE_CACHE=true {{quote(python)}} "$@"

# pytest on the host with docker/.env.test loaded and the cache on, as in the test container
[group('py')]
test *args:
    {{quote(root / "scripts/test-limits.sh")}} wrap {{quote(root / "scripts/in-env.sh")}} test backend {{quote(python)}} -m pytest "$@"

# Write frontend/app/lib/opsnotices/noticeTypes.generated.ts from backend/*/ops_notices.py
[group('py')]
gen-notice-types:
    {{quote(python)}} -I {{quote(backend / "opsnotices/export_schema.py")}}

# Exit 1 with a diff when the generated notice types are stale (needs the poetry venv)
[group('py')]
notice-types-check:
    {{quote(python)}} -I {{quote(backend / "opsnotices/export_schema.py")}} --check
# Regenerate frontend/app/lib/notifications/messageTypes.generated.ts from the message registry; --check fails instead of writing when stale
[group('py')]
gen-message-types *args:
    {{quote(python)}} -I {{quote(backend / "notifications/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/lib/notifications/messageTypes.generated.ts")}} "$@"

# Regenerate frontend/app/features/mmr-requests/summary.generated.ts from org/mmr_requests/schemas.py; --check fails instead of writing when stale
[group('py')]
gen-mmr-summary-types *args:
    {{quote(python)}} -I {{quote(backend / "org/mmr_requests/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/mmr-requests/summary.generated.ts")}} "$@"

# Regenerate frontend/app/features/steam-verification/api.generated.ts from backend/user/steam_verification/schemas.py; --check fails instead of writing when stale
[group('py')]
gen-steam-verification *args:
    {{quote(python)}} -I {{quote(backend / "user/steam_verification/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/steam-verification/api.generated.ts")}} "$@"

# Regenerate frontend/app/features/discord-connect/api.generated.ts from backend/discordbot/install_schemas.py; --check fails instead of writing when stale
[group('py')]
gen-discord-connect-api *args:
    {{quote(python)}} -I {{quote(backend / "discordbot/export_install_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/discord-connect/api.generated.ts")}} "$@"

# Regenerate frontend/app/features/event-discord-preview/schemas.generated.ts from backend/events/discord/preview_schema.py; --check fails instead of writing when stale
[group('py')]
gen-discord-preview *args:
    {{quote(python)}} -I {{quote(backend / "events/discord/export_preview_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/event-discord-preview/schemas.generated.ts")}} "$@"

# Regenerate signup eligibility bindings; --check fails when stale
[group('py')]
gen-signup-eligibility *args:
    {{quote(python)}} -I {{quote(backend / "events/eligibility/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/components/events/eligibility.generated.ts")}} "$@"

# Regenerate event roster template bindings; --check fails when stale
[group('py')]
gen-event-rosters *args:
    {{quote(python)}} -I {{quote(backend / "events/rosters/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/components/events/rosters.generated.ts")}} "$@"

# Regenerate frontend/app/features/bot-access/schemas.generated.ts from backend/lobby/bot_access/schemas.py; --check fails instead of writing when stale
[group('py')]
gen-bot-access-api *args:
    {{quote(python)}} -I {{quote(backend / "lobby/export_bot_access_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/bot-access/schemas.generated.ts")}} "$@"

# Regenerate survey API schemas; --check fails when stale
[group('py')]
gen-surveys-api *args:
    {{quote(python)}} -I {{quote(backend / "surveys/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/surveys/api.generated.ts")}} "$@"

# Regenerate season API schemas; --check fails when stale
[group('py')]
gen-seasons-api *args:
    {{quote(python)}} -I {{quote(backend / "seasons/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/seasons/api.generated.ts")}} "$@"

# Regenerate organization site API schemas; --check fails when stale
[group('py')]
gen-org-site-api *args:
    {{quote(python)}} -I {{quote(backend / "orgsites/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/org-site/api.generated.ts")}} "$@"

# Regenerate Discord permission API schemas; --check fails when stale
[group('py')]
gen-discord-permissions-api *args:
    {{quote(python)}} -I {{quote(backend / "discordbot/permissions/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/discord-permissions/api.generated.ts")}} "$@"

# Regenerate hero-draft config bindings; --check fails instead of writing when stale
[group('py')]
gen-herodraft-config *args:
    {{quote(python)}} -I {{quote(backend / "draft/catalogs/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/components/herodraft/configuration/schemas.generated.ts")}} "$@"

# Regenerate the complete per-game shipped archive; --check fails when stale
[group('py')]
gen-herodraft-archive *args:
    {{quote(python)}} -I {{quote(backend / "draft/catalogs/export_archive.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/components/herodraft/configuration/archive.generated.ts")}} "$@"

# Import the Deadlock catalog from pinned local game files; --check diffs instead of writing
[group('py')]
[no-cd]
import-deadlock-catalog *args:
    {{quote(python)}} -I {{quote(backend / "draft/catalogs/import_deadlock.py")}} "$@"

# Regenerate Discord server-management settings API schemas; --check fails when stale
[group('py')]
gen-discord-server-management-api *args:
    {{quote(python)}} -I {{quote(backend / "discordbot/server_management/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/discord-server-management/api.generated.ts")}} "$@"

# Regenerate Discord membership sync API schemas; --check fails when stale
[group('py')]
gen-discord-membership-sync-api *args:
    {{quote(python)}} -I {{quote(backend / "org/discord_sync/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/discord-membership-sync/api.generated.ts")}} "$@"

# Regenerate organization theme API schemas; --check fails when stale
[group('py')]
gen-org-theme-api *args:
    {{quote(python)}} -I {{quote(backend / "org/theme/export_schema.py")}} \
        | node {{quote(root / "frontend/scripts/zod-from-json-schema.mjs")}} \
            --out {{quote(root / "frontend/app/features/org-theme/api.generated.ts")}} "$@"
