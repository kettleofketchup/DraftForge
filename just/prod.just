# Production environment commands (docker-compose.prod.yaml, :latest images).
# Deploys use `just dev::release`.

set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

root := clean(source_directory() / "..")
python := env("DF_JUST_PYTHON", root / ".venv/bin/python")
container_access := quote(root / "scripts/container-access.sh")
# The slot guard tests point this at a temp dir
media_dir := env("DF_MEDIA_DIR", root / "backend/media")
compose := quote(root / "scripts/in-env.sh") + " - . " + quote(python) + " -m scripts.slots --root " + quote(root) + " compose --stack prod"

[group('prod')]
up:
    #!/usr/bin/env bash
    set -euo pipefail
    media_dir={{quote(media_dir)}}
    mkdir -p "$media_dir"
    # A rootless engine remaps uid 1000, so the ACL grant replaces the chown.
    if {{container_access}} remapped; then
        {{container_access}} dir "$media_dir"
    elif [[ "$(stat -c %u "$media_dir")" != 1000 ]]; then
        echo "WARNING: run sudo chown 1000:1000 ${media_dir} (backend runs as uid 1000)" >&2
    fi
    {{compose}} up --remove-orphans

[group('prod')]
upd:
    {{compose}} up -d --remove-orphans

[group('prod')]
down:
    {{compose}} down --remove-orphans

[group('prod')]
logs:
    {{compose}} logs -f

[group('prod')]
ps:
    {{compose}} ps

[group('prod')]
restart:
    {{compose}} restart

[group('prod')]
stop:
    {{compose}} stop

[group('prod')]
build:
    {{compose}} build

[group('prod')]
pull:
    {{compose}} pull

[group('prod')]
top:
    {{compose}} top

# Run a shell command in a running prod container
[group('prod')]
exec service cmd:
    {{compose}} exec "$1" sh -c "$2"

# Run a one-off shell command in a new prod container (default service: backend)
[group('prod')]
run cmd service="backend":
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -n "${1//[[:space:]]/}" ]]; then
        exec {{compose}} run --rm "$2" sh -c "$1"
    fi
    exec {{compose}} run --rm "$2"
