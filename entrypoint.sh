#!/usr/bin/env bash
# ============================================================================
# Runtime entrypoint. Runs DB migrations + collectstatic (env vars are present
# now, unlike at build time), warms the recommendation model, then starts the
# ASGI server (uvicorn) which serves both HTTP and WebSockets.
# ============================================================================
set -e

# Best-effort steps run under a time limit: one that hangs (a bucket, cache or
# database that never answers) must not keep the server from starting, because
# Render cancels the deploy when no port opens within 15 minutes. The limits add
# up to 10.5 minutes. migrate and collectstatic have none: the server must not
# start without them.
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

echo "==> Applying database migrations"
python manage.py migrate --noinput

echo "==> Collecting static files"
python manage.py collectstatic --noinput

# Render's free plan has no shell, so the boot log is where the media storage
# check shows up: it writes a small file, reads it back, fetches its public URL
# and deletes it.
echo "==> Checking media storage (best-effort)"
best_effort 90s "media storage check failed, uploads or images may not work" python manage.py check_s3

# Best-effort model warm-up. Fails harmlessly on an empty DB (no workers yet)
# or if Redis is briefly unavailable; the app boots either way.
# Create superuser if DJANGO_SUPERUSER_EMAIL is set (one-time bootstrap)
if [ -n "$DJANGO_SUPERUSER_EMAIL" ]; then
    echo "==> Creating superuser (best-effort)"
    best_effort 60s "superuser already exists or creation skipped" python manage.py createsuperuser --noinput
fi

# SEED_DEMO_RESET=YYYY-MM-DD resets the demo data on boots of that day only:
# Render's free plan has no shell to run "seed_demo --reset", and on any other
# day the value is ignored.
echo "==> Seeding demo data (best-effort)"
best_effort 4m "demo seed skipped" python manage.py seed_demo --reset-on "${SEED_DEMO_RESET:-}"

echo "==> Training recommendation model (best-effort)"
best_effort 3m "model training skipped" python manage.py train_recommendation_model

# Render's free plan has no shell, so expired refresh tokens are cleaned up here.
echo "==> Flushing expired refresh tokens (best-effort)"
best_effort 60s "token cleanup skipped" python manage.py flushexpiredtokens

PORT="${PORT:-8000}"
# Daphne is the Channels reference ASGI server and serves HTTP *and* WebSocket.
# (Plain uvicorn ships without a WebSocket implementation, so WS upgrades fall
# through to the HTTP app and 404 — which broke real-time chat.)
echo "==> Starting daphne on 0.0.0.0:${PORT}"
exec daphne -b 0.0.0.0 -p "${PORT}" --proxy-headers core.asgi:application
