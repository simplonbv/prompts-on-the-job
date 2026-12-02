#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Build the server and assets images from sibling checkouts, for a local
# cluster: when pyproject.toml takes kik-os, kik-prompts, kik-oidc or patterns
# from a path (../kik-os, ...), each such checkout is passed to the build as a
# named build context, so no GitHub token is needed.
#
#   tools/build-local-images.sh            # potj/server:dev, potj/assets:dev
#   TAG=test tools/build-local-images.sh   # potj/server:test, potj/assets:test
#
# The checkouts are copied (without .git, .jj, .venv, node_modules and build
# output) into $POTJ_BUILD_CONTEXTS (default ~/.cache/potj-build-contexts)
# first, so the build sees the working copy, uncommitted changes included,
# and nothing else. Needs `docker buildx`; without it, the docker inside a
# running colima VM is used. With git sources in pyproject.toml, build with
# `docker compose build` and a GITHUB_TOKEN instead.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
SIBLINGS=$(dirname "$HERE")
TAG=${TAG:-dev}
STAGE=${POTJ_BUILD_CONTEXTS:-$HOME/.cache/potj-build-contexts}

copy() {  # copy SRC DEST [rsync options...]
    local src=$1 dest=$2
    shift 2
    mkdir -p "$dest"
    rsync -a --delete --delete-excluded \
        --exclude .git --exclude .jj --exclude .venv --exclude node_modules \
        --exclude __pycache__ --exclude '*.egg-info' --exclude /build/ \
        --exclude /dist/ --exclude .ruff_cache --exclude .pytest_cache \
        "$@" "$src/" "$dest/"
}

# The project itself, minus what .containerignore leaves out (anchored at
# the top, as a .dockerignore would) and the local secrets.
copy "$HERE" "$STAGE/prompts-on-the-job" \
    --exclude '/.env*' --exclude /.github-token \
    --exclude-from=<(grep -v -e '^#' -e '^$' "$HERE/.containerignore" | sed 's|^/*|/|')

contexts=()
for name in kik-os kik-prompts kik-oidc patterns; do
    if grep -Eq "^${name} = \{ *path = \"\.\./${name}\"" "$HERE/pyproject.toml"; then
        if [[ ! -f "$SIBLINGS/$name/pyproject.toml" ]]; then
            echo "pyproject.toml wants ../$name, but $SIBLINGS/$name is not a checkout." >&2
            exit 1
        fi
        copy "$SIBLINGS/$name" "$STAGE/$name"
        contexts+=(--build-context "$name=$STAGE/$name")
    fi
done
if [[ ${#contexts[@]} -eq 0 ]]; then
    echo "pyproject.toml has no path sources; use docker compose build with a GITHUB_TOKEN." >&2
    exit 1
fi

if docker buildx version >/dev/null 2>&1; then
    # A credsStore whose helper is gone (Docker Desktop removed) breaks every
    # pull; the base images are public, so build without it.
    config=${DOCKER_CONFIG:-$HOME/.docker}/config.json
    helper=$(sed -n 's/.*"credsStore"[^"]*"\([^"]*\)".*/\1/p' "$config" 2>/dev/null || true)
    if [[ -n "$helper" ]] && ! command -v "docker-credential-$helper" >/dev/null; then
        DOCKER_CONFIG=$(mktemp -d)
        export DOCKER_CONFIG
        trap 'rm -rf "$DOCKER_CONFIG"' EXIT
        echo "docker-credential-$helper is missing: building without stored credentials." >&2
    fi
    buildx=(docker buildx)
elif command -v colima >/dev/null && colima status >/dev/null 2>&1; then
    # colima mounts the home directory into its VM at the same path.
    buildx=(colima ssh -- docker buildx)
else
    echo "Needs docker buildx (or a running colima)." >&2
    exit 1
fi

for target in server assets; do
    echo "Building potj/$target:$TAG" >&2
    "${buildx[@]}" build --load \
        -f "$STAGE/prompts-on-the-job/container/Containerfile" \
        --target "$target" \
        -t "potj/$target:$TAG" \
        "${contexts[@]}" \
        "$STAGE/prompts-on-the-job"
done
