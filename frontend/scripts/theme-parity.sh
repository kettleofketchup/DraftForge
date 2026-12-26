#!/usr/bin/env bash
# Pixel compare of frontend/app: base commit against HEAD. Usage: theme-parity.sh [base]
# For refactors that must not change the look: a commit that adds UI to a captured page fails.
set -euo pipefail
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
spec=visual/theme-parity
unset DF_PW_CONTAINER   # container mode does not forward THEME_PARITY: every test would skip and exit 0
report=$(mktemp)
cd "$root"
base=${1:-$(git merge-base refs/remotes/origin/main HEAD)}
[[ -z $(git status --porcelain -- frontend) ]] || { echo "commit frontend/ first" >&2; exit 2; }
url=$(sed -n 's/^DF_BASE_URL=//p' docker/.env.slot)
[[ -n $url ]] || { echo "no test stack slot; run just test::upd" >&2; exit 2; }

swap() { git restore --source="$1" --staged --worktree -- frontend/app; }

sums() { sha256sum "$1/app/app.css" "$1/app/root.tsx" | cut -d' ' -f1; }

serve() {
    just test::compose restart frontend
    just test::compose restart nginx
    curl -ksf -o /dev/null --retry 60 --retry-delay 2 --retry-all-errors --max-time 30 "$url/about"
    local served
    served=$(just test::compose exec -T frontend sha256sum /app/app/app.css /app/app/root.tsx |
        grep -oE '^[0-9a-f]{64}')
    [[ $served == "$(sums frontend)" ]] || { echo "the container serves another tree" >&2; return 1; }
}

shoot() {   # mode args...: runs the spec, prints how many tests passed; fails when none did or any skipped
    local mode=$1; shift
    : >"$report"
    THEME_PARITY=$mode PLAYWRIGHT_JSON_OUTPUT_FILE=$report \
        just test::pw::spec "$spec" --reporter=list,json "$@" >&2 || return 1   # set -e is off inside $( )
    jq -e 'if .stats.expected > 0 and .stats.skipped == 0 and .stats.unexpected == 0
        then .stats.expected else error("no captures ran") end' "$report"
}

trap 'swap HEAD; rm -f "$report"' EXIT
day=$(date -u +%F)
rm -rf frontend/tests/playwright/e2e/visual/*-snapshots
swap "$base"; serve
recorded=$(shoot record --update-snapshots)
compgen -G 'frontend/tests/playwright/e2e/visual/*-snapshots/*.png' >/dev/null || { echo "no snapshots recorded" >&2; exit 4; }
swap HEAD; serve
compared=$(shoot compare)
[[ $compared == "$recorded" ]] || { echo "recorded $recorded tests, compared $compared" >&2; exit 4; }
echo "parity: $compared tests, zero differing pixels"
[[ $(date -u +%F) == "$day" ]] || { echo "crossed UTC midnight; run again" >&2; exit 3; }
