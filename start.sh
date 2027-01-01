#!/usr/bin/env bash
# Production start command (see Procfile). For local use, run ./serve.sh.
set -e

cd "$(dirname "$0")"

python manage.py migrate --noinput
python manage.py collectstatic --noinput
exec gunicorn myproject.wsgi
