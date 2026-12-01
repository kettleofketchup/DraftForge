#!/bin/sh
# Writes this container's build id for nginx's SSR cache key (nginx/entrypoint.sh),
# then runs "$@". A production build uses its client manifest hash; --per-start
# (the dev server, which has no stable manifest) uses a fresh id on every start.
dir=${DF_BUILD_ID_DIR:-/run/df}
id=""
if [ "$1" = --per-start ]; then
    shift
    id=$(cat /proc/sys/kernel/random/uuid)
else
    for f in /app/build/client/assets/manifest-*.js; do
        [ -e "$f" ] || continue
        id=${f##*/manifest-}
        id=${id%.js}
        break
    done
fi
if [ -n "$id" ] && [ -d "$dir" ]; then
    { printf '%s\n' "$id" > "$dir/frontend-build-id.tmp" &&
        mv "$dir/frontend-build-id.tmp" "$dir/frontend-build-id"; } ||
        echo "docker-build-id: cannot write $dir/frontend-build-id; nginx will not cache SSR pages" >&2
fi
exec "$@"
