#!/usr/bin/env bash
# Nightly backups of the droplet's databases into /srv/backups/<app>/, kept for KEEP_DAYS days.
# Run by mat3s-backup.timer; every dump is checked before it replaces the .tmp name, so a broken
# one never looks like a good backup (and the status page at mat3s.cz/stav warns when one is old).
set -euo pipefail

DEST=/srv/backups
KEEP_DAYS=14
day=$(date +%F)
umask 077
mkdir -p "$DEST/mr_paralympia" "$DEST/carky" "$DEST/zpevnik"

# Mr. Paralympia: Postgres in Docker, dumped as plain SQL.
out="$DEST/mr_paralympia/paralympia-$day.sql.gz"
(cd /srv/mr_paralympia && docker compose exec -T db pg_dump -U paralympia paralympia) | gzip > "$out.tmp"
gzip -dc "$out.tmp" | tail -n 5 | grep -q "PostgreSQL database dump complete"
mv "$out.tmp" "$out"

# Čárky: their own database in Mr. Paralympia's Postgres.
out="$DEST/carky/carky-$day.sql.gz"
(cd /srv/mr_paralympia && docker compose exec -T db pg_dump -U paralympia carky) | gzip > "$out.tmp"
gzip -dc "$out.tmp" | tail -n 5 | grep -q "PostgreSQL database dump complete"
mv "$out.tmp" "$out"

# Zpěvník: SQLite in a Docker volume. SQLite's online backup copies a consistent state even while
# the app writes; the copy is integrity-checked before it is compressed.
src=/var/lib/docker/volumes/zpevnik_sqlite-data/_data/db.sqlite3
out="$DEST/zpevnik/zpevnik-$day.sqlite3"
python3 - "$src" "$out.tmp" <<'PY'
import sqlite3
import sys

src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
result = dst.execute('PRAGMA integrity_check').fetchone()[0]
dst.close()
src.close()
if result != 'ok':
    sys.exit(f'integrity check failed: {result}')
PY
gzip -f "$out.tmp"
mv "$out.tmp.gz" "$out.gz"

find "$DEST" -type f -name '*.gz' -mtime +"$KEEP_DAYS" -delete
find "$DEST" -type f -name '*.tmp*' -mmin +60 -delete
ls -la "$DEST"/*/
