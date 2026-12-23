#!/usr/bin/env bash
# Tests a backup, or puts it back.
#
#   scripts/restore.sh                        tests the newest backup: restores it into an empty folder and checks it
#   scripts/restore.sh <file>                 the same for another backup, for example from the second drive
#   scripts/restore.sh --replace <file>       puts this backup in place of the current memory. The current one is kept
set -euo pipefail
file=
replace=
for argument in "$@"; do
  case $argument in
    --replace) replace=1 ;;
    -*) sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p}' "$0"; exit 1 ;;
    *) file=$(readlink -f "$argument") ;;
  esac
done
cd "$(dirname "$(readlink -f "$0")")/.."
. scripts/lib.sh

newest=$(find "$PWD/data/backups" -maxdepth 1 -name 'jarvis-*.db' 2>/dev/null | sort | tail -1 || true)
if [ -n "$replace" ] && [ -z "$file" ]; then die "Name the backup that should be put back. The newest one is: $newest"; fi
file=${file:-$newest}
[ -f "$file" ] || die "No backup found: ${file:-data/backups is empty}"

target=data/restored-$(date +%Y%m%d-%H%M%S)
mkdir "$target"
trap '[ -n "$replace" ] || rm -rf "$target"; rmdir "$target" 2>/dev/null || true' EXIT
echo "Restoring ${file##*/} into the empty folder $target ..."
get_key | app --network none -v "$(dirname "$file"):/backup:ro" -v "$PWD/$target:/target" "$APP" \
  python -m memory.backup restore "/backup/${file##*/}" /target
[ -n "$replace" ] || exit 0

old=data/before-${target##*restored-}
docker compose stop memory
mkdir "$old"
for part in jarvis.db jarvis.db-wal jarvis.db-shm; do [ ! -e "data/$part" ] || mv "data/$part" "$old/"; done
mv "$target/jarvis.db" data/jarvis.db
rm -f "$TOKEN"                                # the restored memory may not know this token. The next start makes a new one
docker compose start memory
echo "Done. The memory from before is in $old. Unlock JARVIS with: scripts/jarvis"
