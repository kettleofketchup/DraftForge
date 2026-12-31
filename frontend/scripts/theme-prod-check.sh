#!/usr/bin/env bash
# Serve this tree's production build behind the repo's nginx (SSR cache on), run "$@" against it, clean up.
# Needs this worktree's test slot up: its backend answers the API.
set -euo pipefail
[[ $# -gt 0 ]] || { echo "usage: theme-prod-check.sh <command> [args...]" >&2; exit 2; }
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
cd "$root"
backend=$(just test::compose ps -q backend)
frontend=$(just test::compose ps -q frontend)
[[ -n $backend && -n $frontend ]] || { echo "start the slot first: just test::upd" >&2; exit 2; }
image=$(docker inspect -f '{{.Config.Image}}' "$frontend")
nginx_image=$(sed -n 's/^FROM[[:space:]]\+\([^[:space:]]*\).*/\1/p' nginx/Dockerfile | head -n 1)
net=df-theme-prod-$$
live=/etc/letsencrypt/live/dota.kettle.sh
cleanup() {
    docker kill "$net-nginx" "$net-frontend" >/dev/null 2>&1 || true
    docker rm -f "$net-nginx" "$net-frontend" >/dev/null 2>&1 || true
    docker network disconnect "$net" "$backend" >/dev/null 2>&1 || true
    docker network rm "$net" >/dev/null 2>&1 || true
    docker volume rm "$net" >/dev/null 2>&1 || true
}
trap cleanup EXIT
npm --prefix frontend run build
docker network create "$net" >/dev/null
docker volume create "$net" >/dev/null
docker network connect --alias backend "$net" "$backend"
docker run -d --name "$net-frontend" --network "$net" --network-alias frontend \
    -e NODE_ENV=production -e PORT=3000 -e SSR_API_URL=http://backend:8000/api \
    -v "$root/frontend:/app:ro" -v "$net:/run/df" --entrypoint sh "$image" \
    /app/docker-build-id.sh node_modules/.bin/react-router-serve ./build/server/index.js >/dev/null
for _ in $(seq 50); do docker exec "$net-frontend" test -s /run/df/frontend-build-id && break; sleep 0.2; done
docker run -d --name "$net-nginx" --network "$net" -p 127.0.0.1::443 \
    -e NODE_ENV=production -e DOMAIN=localhost \
    -v "$root/nginx/default.template.conf:/etc/nginx/templates/default.template.conf:ro" \
    -v "$root/nginx/entrypoint.sh:/df-entrypoint.sh:ro" -v "$net:/run/df:ro" \
    -v "$root/nginx/data/ssl/cert.crt:$live/fullchain.pem:ro" \
    -v "$root/nginx/data/ssl/cert.key:$live/privkey.pem:ro" \
    --entrypoint sh "$nginx_image" /df-entrypoint.sh >/dev/null
port=$(docker port "$net-nginx" 443/tcp | head -n 1); port=${port##*:}
export DF_BASE_URL=https://localhost:$port DF_BASE_URL_SOURCE=runner   # base-url-resolve.ts trusts only runner and container
curl -ksf --retry 40 --retry-delay 1 --retry-all-errors -o /dev/null "$DF_BASE_URL/about"
"$@"
