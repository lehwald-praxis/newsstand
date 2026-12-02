#!/usr/bin/env bash
# Läuft alle 5 Minuten (crontab). Holt neue Versionen aus GitHub und startet neu.
# Ausschalten:  crontab -e  und die Zeile mit auto-update.sh löschen.
set -euo pipefail
cd "$(dirname "$0")/.."
exec 9>/tmp/newsstand-update.lock
flock -n 9 || exit 0

LOG="$HOME/.cache/newsstand-update.log"
if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt 1000000 ]; then tail -n 200 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"; fi

FAILED="$HOME/.cache/newsstand-update-failed"
git fetch -q origin main
NEW="$(git rev-parse origin/main)"
[ "$(git rev-parse HEAD)" = "$NEW" ] && exit 0
# Eine Version, die schon einmal nicht gebaut werden konnte, nicht immer wieder versuchen
[ -f "$FAILED" ] && [ "$(cat "$FAILED")" = "$NEW" ] && exit 0

OLD="$(git rev-parse --short HEAD)"
git checkout -q main
git pull -q --ff-only origin main
echo "$(date '+%F %T') Update $OLD → $(git rev-parse --short HEAD)"
if git log -1 --format="%h vom %cd" --date=format:"%d.%m.%Y %H:%M" > newsstand/VERSION; docker compose up -d --build --remove-orphans; then
  docker image prune -f >/dev/null
else
  echo "$(date '+%F %T') ❌ Bauen fehlgeschlagen – zurück auf $OLD"
  echo "$NEW" > "$FAILED"
  git checkout -q "$OLD"
  git log -1 --format="%h vom %cd" --date=format:"%d.%m.%Y %H:%M" > newsstand/VERSION; docker compose up -d --build
fi
