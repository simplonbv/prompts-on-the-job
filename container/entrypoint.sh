#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
#
#   potj-entrypoint setup            migrate, build the stylesheet, gather the
#                                    static files, make the hub, its
#                                    administrator and the language model when
#                                    missing (kik_setup) — for compose
#   potj-entrypoint k8s-setup        Kubernetes setup Job: migrate, sync the
#                                    hubs from KIK_MUNICIPALITIES_FILE
#                                    (potj_hubs_sync), then kik_setup; no
#                                    collectstatic (the assets image has them)
#   potj-entrypoint wait-migrations  wait until every migration is applied
#                                    (migrate --check every 5 s), then exit 0
#   potj-entrypoint check-municipalities [FILE...]
#                                    check municipality lists without applying
#                                    them (potj_hubs_check); no file: stdin.
#                                    Needs no database or secret key
#   potj-entrypoint web              daphne: HTTP and the assistant's sockets
#   potj-entrypoint <cmd>            anything else: django-admin <cmd>
#
# Runs the virtual environment's programs directly (not `uv run`), so nothing
# but /srv/data and /tmp has to be writable.
set -euo pipefail
VENV="${VIRTUAL_ENV:-/srv/.venv}"
M="$VENV/bin/python -m django"

export KIK_HOSTS="${HOST}"
export PYTHONPATH="/srv${PYTHONPATH:+:$PYTHONPATH}"
export KIK_CSRF_ORIGINS="${ORIGIN:-https://$HOST}"

tag_names() {
    # Name every Prompts tag in every language it lacks (the model writes
    # them; a tag made while no model answered has only its own). Only the
    # missing ones, so after the first run it is quick; it never fails the
    # setup and gives up after five minutes.
    timeout 300 $M prompts_tags || echo "prompts_tags did not finish; tags keep the names they have." >&2
}

setup() {
    $M migrate --noinput
    # Hand the static files to nginx (the shared volume), refreshed on every
    # start so an upgraded image never serves the previous version's files.
    $M collectstatic --noinput --clear -v 0
    $M kik_setup
    tag_names
}

k8s_setup() {
    $M migrate --noinput
    if [[ -n "${KIK_MUNICIPALITIES_FILE:-}" ]]; then
        $M potj_hubs_sync --file "$KIK_MUNICIPALITIES_FILE" \
            --grant-usage-to "${KIK_GRANT_USAGE_TO:-}"
    else
        echo "KIK_MUNICIPALITIES_FILE is not set: not syncing the hubs." >&2
    fi
    $M kik_setup
    tag_names
}

wait_migrations() {
    # PID 1 ignores TERM without a handler: stop when asked.
    trap 'exit 143' TERM INT
    until $M migrate --check >/dev/null 2>&1; do
        echo "Waiting for the migrations to be applied..." >&2
        sleep 5
    done
    echo "All migrations are applied." >&2
}

case "${1:-web}" in
    setup) setup ;;
    k8s-setup) k8s_setup ;;
    wait-migrations) wait_migrations ;;
    # Only reads the lists: the development settings spare it a secret key.
    check-municipalities) shift; KIK_DEBUG=1 exec $M potj_hubs_check "$@" ;;
    web)   exec "$VENV/bin/daphne" -b 0.0.0.0 -p 8000 --proxy-headers kik_os.project.asgi:application ;;
    *)     exec $M "$@" ;;
esac
