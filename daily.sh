#!/usr/bin/env bash
# Daily jobs, run by the scheduled Railway service (see docs/backups.md).
# Each job runs even if another one fails. The backup comes first.
cd "$(dirname "$0")" || exit 1
PATH="$PWD/.venv/bin:$PATH"

status=0
python manage.py backup_database || status=1
python manage.py update_names || status=1
python manage.py update_curators || status=1
python manage.py update_requests || status=1
python manage.py update_activity || status=1
exit $status
