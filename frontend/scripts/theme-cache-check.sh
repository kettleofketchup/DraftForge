#!/usr/bin/env bash
# Every path's HTML must be the same whatever the theme cookies are, and nginx must serve it from
# its SSR cache. Usage: theme-cache-check.sh <path>...  Reads DF_BASE_URL; run it under theme-prod-check.sh.
set -euo pipefail
[[ $# -gt 0 ]] || { echo "usage: theme-cache-check.sh <path>..." >&2; exit 2; }
: "${DF_BASE_URL:?run this under theme-prod-check.sh}"
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
failed=0
fail() { echo "FAIL $1" >&2; failed=1; }
# A response that sets a cookie is not cached, so df-locale is always sent.
cookies=('df-locale=en' 'df-locale=en; df-theme=aegis' 'df-locale=en; df-org-themes=off')
for path in "$@"; do
    for i in "${!cookies[@]}"; do
        what="$path with '${cookies[i]}'"
        status=$(curl -ksL -H "Cookie: ${cookies[i]}" -D "$dir/head" -o "$dir/$i" -w '%{http_code}' "$DF_BASE_URL$path")
        [[ $status == 200 ]] || fail "$what: HTTP $status"
        cache=$(tr -d '\r' <"$dir/head" | sed -n 's/^[Xx]-[Cc]ache-[Ss]tatus: *//p' | tail -n 1)
        echo "$what: $status, ${cache:-no cache status}, $(wc -c <"$dir/$i") bytes"
        cmp -s "$dir/0" "$dir/$i" || fail "$what: the HTML differs from the first response"
        # `/` and `/about` are prerendered files that nginx does not cache.
        [[ $i == 0 || $path == / || $path == /about || $cache == HIT ]] || fail "$what: not from the cache"
    done
done
exit "$failed"
