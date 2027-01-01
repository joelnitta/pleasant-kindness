#!/usr/bin/env bash
# Check that a downloaded backup can be restored, on your own computer:
#   ./check_backup.sh ~/Downloads/ppg-members-....json.gz.age
# Uses a temporary database, which is deleted at the end.
set -e

if [ ! -f "$1" ]; then
  echo "Usage: $0 BACKUP_FILE" >&2
  exit 1
fi
backup="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
cd "$(dirname "$0")"

folder="$(mktemp -d)"
trap 'rm -rf "$folder"' EXIT
export DEBUG=1 PGDATABASE="" SQLITE_PATH="$folder/check.sqlite3"

python manage.py migrate --verbosity 0
python manage.py restore_backup "$backup"
