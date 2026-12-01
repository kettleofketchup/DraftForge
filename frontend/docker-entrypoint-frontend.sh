#!/bin/sh
set -e

# Only clean cache if VITE_FORCE_OPTIMIZE is set (for fresh starts)
if [ "$VITE_FORCE_OPTIMIZE" = "true" ]; then
    echo "Force optimize requested - cleaning Vite cache..."
    # .vite and .react-router are volume mount points: empty them, don't remove them.
    find node_modules/.vite .react-router -mindepth 1 -delete 2>/dev/null || true
    rm -rf node_modules/.cache
fi

echo "Starting dev server..."
# Vite 7+ handles dependency optimization automatically
exec /bin/sh /app/docker-build-id.sh --per-start npx react-router dev --port 3000 --host 0.0.0.0
