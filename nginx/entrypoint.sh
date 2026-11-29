#!/bin/sh
set -e

envsubst '${NODE_ENV} ${RELEASE} ${DEBUG} ${DOMAIN} ${FRONTEND_HOST} ${FRONTEND_PORT} ${BACKEND_HOST} ${BACKEND_PORT}' < /etc/nginx/templates/default.template.conf > /etc/nginx/conf.d/default.conf

# The SSR cache key starts with the frontend container's address
# ($df_frontend in default.template.conf). A new frontend build is a new
# container, so cached HTML from the previous build stops matching.
FRONTEND_CONF=/etc/nginx/df/frontend.conf
mkdir -p "${FRONTEND_CONF%/*}"

write_frontend_conf() {
    # shellcheck disable=SC2016
    printf 'set $df_frontend "%s";\n' "$1" > "$FRONTEND_CONF.tmp"
    mv "$FRONTEND_CONF.tmp" "$FRONTEND_CONF"
}

frontend_addr() {
    getent hosts frontend | awk '{print $1}' | sort | tr '\n' ' ' | sed 's/ $//'
}

write_frontend_conf "$(frontend_addr || true)"

# nginx resolves upstream hostnames once, at startup. When a frontend or backend
# container is recreated or restarted it gets a new IP and nginx keeps proxying to
# the old one. Reload (graceful) whenever either name resolves to something new.
snapshot() {
    out=""
    for host in "$@"; do
        out="$out $(getent hosts "$host")" || return 1
    done
    echo "$out"
}

watch_upstreams() {
    last=$(snapshot "$@" || true)
    while sleep "${UPSTREAM_WATCH_INTERVAL:-5}"; do
        now=$(snapshot "$@") || continue
        [ "$now" != "$last" ] || continue
        addr=$(frontend_addr) || continue
        write_frontend_conf "$addr"
        if nginx -s reload; then
            echo "entrypoint: upstreams changed, reloaded; SSR cache key frontend=$addr"
            last=$now
        fi
    done
}

watch_upstreams frontend backend &

exec nginx -g 'daemon off;'
