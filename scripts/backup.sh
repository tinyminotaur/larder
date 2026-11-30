#!/usr/bin/env bash
# Nightly copy of the database (SQLite online backup, safe while the app runs). Photos are re-downloadable from Paprika. Keeps 14 days.
set -euo pipefail
cd "$(dirname "$0")/.."
dest=data/backups; day=$(date +%F)
mkdir -p "$dest"
sqlite3 data/larder.sqlite3 ".backup '$dest/larder-$day.sqlite3'"
gzip -f "$dest/larder-$day.sqlite3"
find "$dest" -type f -mtime +14 -delete
echo "backup ok: $(ls "$dest" | wc -l) files, $(du -sh "$dest" | cut -f1)"
