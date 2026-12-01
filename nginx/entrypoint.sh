#!/bin/sh
set -e

envsubst '${NODE_ENV} ${RELEASE} ${DEBUG} ${DOMAIN} ${FRONTEND_HOST} ${FRONTEND_PORT} ${BACKEND_HOST} ${BACKEND_PORT}' < /etc/nginx/templates/default.template.conf > /etc/nginx/conf.d/default.conf

# The SSR cache key starts with the frontend's build id ($df_build in
# default.template.conf), which the frontend writes to a shared volume at start
# (frontend/docker-build-id.sh). No id: the SSR cache is off.
BUILD_ID_FILE=${FRONTEND_BUILD_ID_FILE:-/run/df/frontend-build-id}
BUILD_CONF=/etc/nginx/df/frontend.conf
mkdir -p "${BUILD_CONF%/*}"

build_id() {
    head -c 128 "$BUILD_ID_FILE" 2>/dev/null | tr -cd 'A-Za-z0-9_-' || true
}

write_build_conf() {
    # shellcheck disable=SC2016
    printf 'set $df_build "%s";\n' "$1" > "$BUILD_CONF.tmp"
    mv "$BUILD_CONF.tmp" "$BUILD_CONF"
}

initial_build=$(build_id)
write_build_conf "$initial_build"

# nginx resolves upstream hostnames once, at startup. When a frontend or backend
# container is recreated or restarted it gets a new IP and nginx keeps proxying to
# the old one. Reload (graceful) whenever either name resolves to something new,
# or the frontend build id changes.
snapshot() {
    out=""
    for host in "$@"; do
        out="$out $(getent hosts "$host")" || return 1
    done
    echo "$out"
}

watch_upstreams() {
    last=$(snapshot "$@" || true)
    last_build=$initial_build
    while sleep "${UPSTREAM_WATCH_INTERVAL:-5}"; do
        now=$(snapshot "$@") || continue
        build=$(build_id)
        [ "$now" != "$last" ] || [ "$build" != "$last_build" ] || continue
        write_build_conf "$build"
        if nginx -s reload; then
            echo "entrypoint: upstreams or frontend build changed, reloaded; SSR cache key build=${build:-<none>}"
            last=$now
            last_build=$build
        fi
    done
}

watch_upstreams frontend backend &

exec nginx -g 'daemon off;'
