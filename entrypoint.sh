#!/usr/bin/env bash
# ============================================================================
# Runtime entrypoint. Applies the DB migrations (env vars are present now,
# unlike at build time), runs the best-effort boot tasks, then starts the ASGI
# server (daphne), which serves both HTTP and WebSockets.
#
# Render's free plan (0.1 CPU) runs this script on every deploy and every time
# the instance wakes up, and each `python manage.py ...` spends about 20 s
# loading Django before doing anything. So the static files are collected when
# the image is built (Dockerfile), the best-effort steps share one Django
# process, and neither migrate nor that process loads the recommendation engine
# (scikit-learn), which only the server needs.
# ============================================================================
set -e

# A best-effort step runs under a time limit: one that hangs (a bucket, cache or
# database that never answers) must not keep the server from starting, because
# Render cancels the deploy when no port opens within 15 minutes. migrate (and
# collectstatic, when the image lacks the static files) has none: the server
# must not start without it.
# Usage: best_effort <limit> <warning> <command...>
best_effort() {
    local limit="$1" warning="$2" status=0
    shift 2
    timeout --kill-after=10s "$limit" "$@" || status=$?
    if [ "$status" -eq 124 ] || [ "$status" -eq 137 ]; then
        echo "WARN: stopped after ${limit}: ${warning}"
    elif [ "$status" -ne 0 ]; then
        echo "WARN: ${warning}"
    fi
}

# --skip-checks: Django's system checks import the URLs, the views and, with
# them, the recommendation engine and scikit-learn, which nearly double this
# process's start-up time and are never used here. CI runs the checks on every
# change (manage.py test).
echo "==> Applying database migrations"
python manage.py migrate --noinput --skip-checks

# The image comes with the static files. Collect them here only if it does not
# (an image built without that step): without their manifest the admin login,
# which is also Render's health check, answers 500.
if [ ! -f staticfiles/staticfiles.json ]; then
    echo "==> Collecting static files"
    python manage.py collectstatic --noinput
fi

# Media storage check, superuser, demo seed, knowledge base and cleanup of expired tokens, old
# conversations and old traces, in one Django process (users/management/commands/boot_tasks.py),
# each with its own limit (they add up to 9.5 minutes). Python cannot stop a step blocked inside C
# code, such as a query waiting on the database, so the whole process has a
# limit too, with room for loading Django. The cleaning of stored photos is not in
# that sum: it only runs on the day that CLEAN_STORED_PHOTOS says, after all the
# others. The recommendation model is trained by the server process itself when it
# starts (core/asgi.py).
echo "==> Running the boot tasks in one process (best-effort)"
best_effort 10m "boot tasks did not finish: the steps after the last one shown did not run" python manage.py boot_tasks

PORT="${PORT:-8000}"
# Daphne is the Channels reference ASGI server and serves HTTP *and* WebSocket.
# (Plain uvicorn ships without a WebSocket implementation, so WS upgrades fall
# through to the HTTP app and 404 — which broke real-time chat.)
echo "==> Starting daphne on 0.0.0.0:${PORT}"
exec daphne -b 0.0.0.0 -p "${PORT}" --proxy-headers core.asgi:application
