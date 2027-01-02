#!/usr/bin/env bash
# Outputs SHA256 of all files that affect test DB content
# Usage: hash-test-db-sources.sh [--list] [repo-root]  (default root: the checkout holding this script)
#   --list  print the hashed files instead of the hash
#
# Inputs: the populate code, every models file and migration, and each backend
# module the populate code imports directly (it creates or shapes the rows),
# plus the event lifecycle, tournament sync and signup write-path modules
# (the listed events/signups modules, roster, tournament_sync, event_lifecycle,
# lobby_password, repeater), because populate drives the signup write path
# through them.
# The seasons engine and the standings, rounds, playoffs, withdrawal and MMR cap
# services are hashed too: populate drives schedule generation, Swiss pairing,
# standings, playoff seeding, withdrawal and cap checks through them.
# Draft catalog/configuration code and manifests are hashed too: HeroDraft.save
# resolves and freezes its configuration snapshot through them.
# Not the transitive closure: that is most of the backend, so every PR would
# repopulate. Modules that never change rows (app/cache_utils.py) are left out.
# scripts/slot_tests/test_hash_test_db_sources.py fails when populate gains a
# direct import that is not listed here.
set -euo pipefail

list=false
if [[ "${1:-}" == --list ]]; then
    list=true
    shift
fi

cd "${1:-$(git -C "$(dirname "${BASH_SOURCE[0]}")/.." rev-parse --show-toplevel)}"

populate_imports=(
    backend/common/game.py
    backend/common/utils.py
    backend/config/promotion_sync.py
    backend/discordbot/permissions/flags.py
    backend/discordbot/server_management/constants.py
    backend/draft/services/pool.py
    backend/draft/services/team_history.py
    backend/draft/services/team_reset.py
    backend/discordbot/services/users.py
    backend/events/constants.py
    backend/events/event_lifecycle.py
    backend/events/lobby_password.py
    backend/events/ready_check_constants.py
    backend/events/repeater.py
    backend/events/reopen.py
    backend/events/signup_windows.py
    backend/events/roster.py
    backend/events/rosters/backfill.py
    backend/events/rosters/materialize.py
    backend/events/rosters/schemas.py
    backend/events/signups/capacity.py
    backend/events/signups/input.py
    backend/events/signups/ledger.py
    backend/events/signups/lifecycle.py
    backend/events/signups/line.py
    backend/events/signups/recording.py
    backend/events/signups/registration.py
    backend/events/signups/reinstate.py
    backend/events/signups/requirements.py
    backend/events/signups/reread.py
    backend/events/signups/void.py
    backend/events/signups/waitlist.py
    backend/events/eligibility/store.py
    backend/events/tournament_sync.py
    backend/lobby/client.py
    backend/lobby/passwords.py
    backend/lobby/services.py
    backend/lobby/states.py
    backend/notifications/policy/store.py
    backend/org/api_connections/runs.py
    backend/org/conduct/constants.py
    backend/org/conduct/finalize.py
    backend/org/contributions/kinds.py
    backend/org/contributions/services.py
    backend/org/discord_sync/config.py
    backend/org/feature_keys.py
    backend/org/features.py
    backend/org/integration/contacts.py
    backend/org/integration/receipts.py
    backend/org/leadership/lifecycle.py
    backend/org/leadership/reviews.py
    backend/org/leadership/traits.py
    backend/org/mmr.py
    backend/org/standing/api.py
    backend/org/standing/ledger.py
    backend/org/standing/registry.py
    backend/org/theme/schemas.py
    backend/org/theme/service.py
    backend/seasons/api_schemas.py
    backend/seasons/engine/bracket.py
    backend/seasons/engine/results.py
    backend/seasons/engine/round_robin.py
    backend/seasons/engine/slots.py
    backend/seasons/engine/standings.py
    backend/seasons/engine/swiss.py
    backend/seasons/errors.py
    backend/seasons/notices/emit.py
    backend/seasons/notices/schemas.py
    backend/seasons/services/lifecycle.py
    backend/seasons/services/mmr_caps.py
    backend/seasons/services/playoffs.py
    backend/seasons/services/registration.py
    backend/seasons/services/reschedule.py
    backend/seasons/services/results.py
    backend/seasons/services/rounds.py
    backend/seasons/services/schedule.py
    backend/seasons/services/standings.py
    backend/seasons/services/templates.py
    backend/seasons/services/withdrawal.py
    backend/steam/functions/stats_update.py
    backend/steam/mocks/mock_match_generator.py
    backend/surveys/schemas.py
    backend/surveys/services/lifecycle.py
    backend/surveys/services/templates.py
    backend/tests/dota_lobby_sim.py
    backend/tests/helpers/dates.py
    backend/tests/helpers/steam_match.py
    backend/tests/test_auth.py
    backend/tournament/choices.py
    backend/tournament/services/bracket_placement.py
    backend/tournament/services/game_lineup.py
    backend/tournament/services/team_management.py
    backend/user/steam_accounts.py
)

# Tracked and untracked-but-not-ignored files only: git never descends into
# ignored runtime dirs (backend/media, __pycache__), which can hold unreadable
# container-owned trees.
files=$({
    git ls-files --cached --others --exclude-standard -- backend |
        while IFS= read -r f; do
            [[ -f "$f" ]] || continue
            case "$f" in
                backend/draft/catalogs/data/*/*) ;;
                backend/tests/populate.py | \
                backend/tests/populate/*.py | \
                backend/tests/data/*.py | \
                backend/tests/helpers/tournament_config.py | \
                backend/app/management/commands/populate_*.py | \
                backend/*/migrations/*.py | \
                backend/draft/catalogs/*.py | \
                backend/draft/catalogs/data/*.json | \
                backend/draft/services/configuration/*.py | \
                backend/*/models/*.py | \
                backend/*/models_*.py | \
                */models.py) echo "$f" ;;
            esac
        done
    for f in "${populate_imports[@]}"; do
        if [[ -f "$f" ]]; then echo "$f"; fi
    done
} | LC_ALL=C sort -u)

if $list; then
    echo "$files"
else
    echo "$files" | xargs cat | sha256sum | cut -d' ' -f1
fi
