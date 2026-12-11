# Docker build and push commands

set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

root := clean(source_directory() / "../..")
python := env("DF_JUST_PYTHON", root / ".venv/bin/python")
stack_images := "cd " + quote(root) + " && " + quote(python) + " -m scripts.stack_images"
just := quote(just_executable()) + " --justfile " + quote(root / "justfile")
registry := "ghcr.io/kettleofketchup/draftforge"
ci_registry := "ghcr.io/kettleofketchup/draftforge-ci"
zot := env("DF_ZOT_REGISTRY", "zot.zot.svc.cluster.local:5000")

mod backend 'backend.just'
mod frontend 'frontend.just'
mod nginx 'nginx.just'
mod release 'release.just'
mod db 'db.just'

# Build backend, frontend and nginx images in parallel (--push to push them)
[group('docker')]
all-build *flags:
    {{just}} docker::parallel "$@" -- docker::backend::build docker::frontend::build docker::nginx::build

# Build and push all images, plus the CI Playwright runner
[group('docker')]
all-push:
    {{just}} docker::parallel --push -- docker::backend::build docker::frontend::build docker::nginx::build docker::frontend::build-pw

# Pull all images (prod and -dev) by content hash, falling back to :latest; with DF_PW_CONTAINER=1 also the Playwright runner
[group('docker')]
all-pull:
    #!/usr/bin/env bash
    set -euo pipefail
    recipes=(docker::backend::pull docker::frontend::pull docker::nginx::pull)
    if [[ "${DF_PW_CONTAINER-}" == 1 ]]; then
        recipes+=(docker::frontend::pull-pw)
    fi
    {{just}} docker::parallel -- "${recipes[@]}"

# Pull the three images the test stack runs (backend-dev, frontend-dev, nginx) by content hash; with DF_PW_CONTAINER=1 also the Playwright runner
[group('docker')]
test-pull:
    #!/usr/bin/env bash
    set -euo pipefail
    recipes=(docker::backend::pull-dev docker::frontend::pull-dev docker::nginx::pull)
    if [[ "${DF_PW_CONTAINER-}" == 1 ]]; then
        recipes+=(docker::frontend::pull-pw)
    fi
    {{just}} docker::parallel -- "${recipes[@]}"

# Pull the test/dev stack images whose content-hash tag is not local (docker::test-pull's recipes, only those, by hash only and without moving :latest); a failed pull leaves that service on :latest with a warning
[private]
ensure-stack-images:
    #!/usr/bin/env bash
    set -euo pipefail
    if ! out=$({{stack_images}} missing); then
        echo "warning: could not check this checkout's stack images; services without one run :latest" >&2
        exit 0
    fi
    [[ -n "$out" ]] || exit 0
    mapfile -t recipes <<< "$out"
    echo "Pulling this checkout's stack images by content hash: ${recipes[*]}"
    DF_PULL_KEEP_LATEST=1 {{just}} docker::parallel -- "${recipes[@]}" \
        || echo "warning: some stack images could not be pulled; those services run :latest" >&2

# Print DF_BACKEND_DEV_TAG, DF_FRONTEND_DEV_TAG and DF_NGINX_TAG (and DF_PW_IMAGE with DF_PW_CONTAINER=1) as KEY=VALUE: this checkout's content hash when that image is local, else latest
[group('docker')]
stack-tags:
    {{stack_images}} env

# Output content hashes for Docker images
[group('docker')]
hash service="all":
    #!/usr/bin/env bash
    set -euo pipefail
    cd {{quote(root)}}
    if [[ "$1" == "all" ]]; then
        echo "frontend: $(./scripts/hash-docker-image.sh frontend | cut -c1-12)..."
        echo "playwright: $(./scripts/hash-docker-image.sh playwright | cut -c1-12)..."
        echo "backend:  $(./scripts/hash-docker-image.sh backend | cut -c1-12)..."
        echo "nginx:    $(./scripts/hash-docker-image.sh nginx | cut -c1-12)..."
    else
        ./scripts/hash-docker-image.sh "$1"
    fi

# docker buildx build one image for linux/amd64. --mode=trusted (default; hosted main/release, and the hosted prepare job with --hash-only): tags :latest and :<content-hash> (plus :<version> with --release); --push pushes and writes GHCR :buildcache, otherwise loads locally; --hash-only tags only :<content-hash> and leaves :buildcache alone; --no-cache neither reads nor writes :buildcache. --mode=pr --pr=<n> (prepare on the home runner): pushes only draftforge-ci/<img>:pr-<n>-<hash>, reads Zot's per-PR cache and GHCR :buildcache, writes only Zot's per-PR cache
[private]
buildx service image target dockerfile context *flags:
    #!/usr/bin/env bash
    set -euo pipefail
    cd {{quote(root)}}
    service=$1 name=$2 image="{{registry}}/$2" target=$3 dockerfile=$4 context=$5
    mode=trusted pr="" push=false release=false hash_only=false no_cache=false
    usage="use --push, --release, --hash-only, --no-cache, --mode=trusted|pr, --pr=<n>"
    for flag in "${@:6}"; do
        case "$flag" in
            --push) push=true ;;
            --release) release=true ;;
            --hash-only) hash_only=true ;;
            --no-cache) no_cache=true ;;
            --mode=*) mode=${flag#--mode=} ;;
            --pr=*) pr=${flag#--pr=} ;;
            *) echo "docker: unknown option $flag ($usage)" >&2; exit 2 ;;
        esac
    done
    case "$mode" in
        trusted)
            if [[ -n "$pr" ]]; then
                echo "docker: --pr needs --mode=pr" >&2
                exit 2
            fi
            if [[ "$hash_only" == true && "$release" == true ]]; then
                echo "docker: --hash-only and --release are exclusive" >&2
                exit 2
            fi
            ;;
        pr)
            if [[ ! "$pr" =~ ^[0-9]+$ ]]; then
                echo "docker: --mode=pr needs a numeric --pr=<n>" >&2
                exit 2
            fi
            if [[ "$release" == true || "$no_cache" == true || "$hash_only" == true ]]; then
                echo "docker: --mode=pr does not take --release, --no-cache or --hash-only" >&2
                exit 2
            fi
            ;;
        *) echo "docker: unknown mode $mode ($usage)" >&2; exit 2 ;;
    esac
    hash=$(./scripts/hash-docker-image.sh "$service")
    args=(--file "$dockerfile" --target "$target" --platform linux/amd64)
    # podman's buildx shim rejects BuildKit's type=registry cache syntax and --provenance.
    registry_cache=true
    if docker --version 2>/dev/null | grep -qi podman; then
        registry_cache=false
    fi
    if [[ "$mode" == pr || "$registry_cache" == true ]]; then
        args+=(--provenance=false)
    fi
    if [[ "$mode" == pr ]]; then
        # Never a draftforge/ tag, never :latest, never a GHCR cache-to: a PR build
        # must not be able to change what main, tags or releases read.
        zot_cache="{{zot}}/buildcache/pr/draftforge/$name:pr-$pr"
        args+=(--tag "{{ci_registry}}/$name:pr-$pr-$hash")
        args+=(--cache-from "type=registry,ref=$zot_cache")
        args+=(--cache-from "type=registry,ref=$image:buildcache")
        args+=(--cache-to "type=registry,ref=$zot_cache,mode=max,image-manifest=true,oci-mediatypes=true,ignore-error=true")
        args+=(--push)
    else
        version=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml | head -n 1)
        if [[ "$hash_only" == false ]]; then
            args+=(--tag "$image:latest")
        fi
        if [[ "$release" == true ]]; then
            args+=(--tag "$image:$version")
        fi
        args+=(--tag "$image:$hash")
        # A release neither reads nor overwrites the :buildcache that main and previews read.
        if [[ "$no_cache" == true ]]; then
            args+=(--no-cache)
        elif [[ "$registry_cache" == true ]]; then
            args+=(--cache-from "type=registry,ref=$image:buildcache")
        fi
        if [[ "$push" == true ]]; then
            if [[ "$registry_cache" == true && "$hash_only" == false && "$no_cache" == false ]]; then
                args+=(--cache-to "type=registry,ref=$image:buildcache,mode=max")
            fi
            args+=(--push)
        else
            args+=(--load)
        fi
    fi
    if [[ "$registry_cache" == true ]]; then
        meta=$(mktemp)
        trap 'rm -f "$meta"' EXIT
        args+=(--metadata-file "$meta")
    fi
    echo "Running: docker buildx build ${args[*]} $context"
    start=$SECONDS
    docker buildx build "${args[@]}" "$context"
    if [[ "$registry_cache" == true ]]; then
        python3 -I scripts/buildx_timing.py --metadata-file "$meta" \
            --label "$2 ($target)" --seconds "$((SECONDS - start))" || true
    fi

# Pull <image>:<content-hash>, else :latest, and also tag it :latest (the prod compose file and stacks without their hash image run :latest; test and dev stacks otherwise run :<content-hash>, see scripts/stack_images.py). DF_PULL_KEEP_LATEST=1 pulls only by hash and never moves :latest. With DF_CI_PR=<n> (test jobs after prepare ran on the home runner) first try that PR's draftforge-ci/<image>:pr-<n>-<hash> and tag it as the draftforge/ hash too
[private]
pull-image service image:
    #!/usr/bin/env bash
    set -euo pipefail
    cd {{quote(root)}}
    image="{{registry}}/$2"
    hash=$(./scripts/hash-docker-image.sh "$1")
    keep_latest="${DF_PULL_KEEP_LATEST-}"
    tag_latest() {
        if [[ "$keep_latest" != 1 ]]; then
            docker tag "$1" "$image:latest"
        fi
    }
    pr="${DF_CI_PR-}"
    if [[ -n "$pr" && ! "$pr" =~ ^[0-9]+$ ]]; then
        echo "  ✗ DF_CI_PR must be a PR number, got '$pr'" >&2
        exit 2
    fi
    if [[ -n "$pr" ]]; then
        ci="{{ci_registry}}/$2:pr-$pr-$hash"
        if docker pull -q "$ci" >/dev/null 2>&1; then
            echo "  ✓ Found PR $pr image $ci"
            docker tag "$ci" "$image:$hash"
            tag_latest "$ci"
            exit 0
        fi
        echo "  No PR $pr image for $2, trying $image..."
    fi
    echo "Pulling $image by hash (${hash:0:12}...)..."
    if docker pull -q "$image:$hash" >/dev/null 2>&1; then
        echo "  ✓ Found exact match for $image (hash: ${hash:0:12}...)"
        tag_latest "$image:$hash"
        exit 0
    fi
    if [[ "$keep_latest" == 1 ]]; then
        echo "  ✗ No $image:${hash:0:12}... to pull" >&2
        exit 1
    fi
    echo "  Hash not found, trying $image:latest..."
    if docker pull -q "$image:latest" >/dev/null 2>&1; then
        echo "  ✓ Pulled $image:latest"
        exit 0
    fi
    echo "  ✗ No image available for $image" >&2
    exit 1

# Run just recipes in parallel and fail if any fails: parallel [flags...] -- recipe...
[private]
parallel *args:
    #!/usr/bin/env bash
    set -euo pipefail
    flags=()
    while [[ $# -gt 0 && "$1" != "--" ]]; do
        flags+=("$1")
        shift
    done
    if [[ $# -eq 0 ]]; then
        echo "docker::parallel: missing -- before the recipe list" >&2
        exit 2
    fi
    shift
    pids=()
    for recipe in "$@"; do
        {{just}} "$recipe" ${flags[@]+"${flags[@]}"} &
        pids+=("$!")
    done
    failed=0
    for i in "${!pids[@]}"; do
        if ! wait "${pids[$i]}"; then
            echo "✗ ${*:$((i + 1)):1} failed" >&2
            failed=1
        fi
    done
    exit "$failed"
