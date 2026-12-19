#!/usr/bin/env bash
# Create a private logical backup; never modifies or deletes database rows.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p deploy/.backups
chmod 700 deploy/.backups
git check-ignore deploy/.backups >/dev/null || { echo "Backup folder is not ignored"; exit 1; }
backup="deploy/.backups/knowvia-$(date -u +%Y%m%dT%H%M%S)-$$.dump"
trap 'rm -f "$backup.part"' EXIT
bash deploy/stack.sh exec -T db sh -ec 'export PGPASSWORD="$KNOWVIA_DB_PASSWORD"; exec pg_dump -h 127.0.0.1 -U knowvia_app -d knowvia_aws -Fc --no-owner --no-acl' > "$backup.part"
# Check archive readability; a real restore rehearsal on a different DB is still required.
bash deploy/stack.sh exec -T db pg_restore --list < "$backup.part" >/dev/null
mv "$backup.part" "$backup"
chmod 600 "$backup"
echo "Private backup saved: $backup"
