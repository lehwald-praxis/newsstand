#!/usr/bin/env bash
# Einmalige Einrichtung auf dem Server.  Aufruf:  ./scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
DIR="$(pwd)"

if ! docker network inspect newsstand >/dev/null 2>&1; then
  echo "❌ Das Netzwerk „newsstand“ fehlt. Bitte zuerst den Praxis-Hub aktualisieren:"
  echo "   cd ~/praxis-hub && ./scripts/update.sh"
  exit 1
fi

if [ ! -f .env ]; then
  echo "Passwort für den Newsstand festlegen (wird beim Tippen nicht angezeigt)."
  while true; do
    read -rsp "Passwort: " pw1; echo
    read -rsp "Noch einmal: " pw2; echo
    if [ "$pw1" != "$pw2" ]; then echo "Die beiden Eingaben sind verschieden – noch einmal."; continue; fi
    if [ ${#pw1} -lt 10 ]; then echo "Bitte mindestens 10 Zeichen."; continue; fi
    case "$pw1" in *"'"*) echo "Bitte ohne Apostroph (')."; continue;; esac
    break
  done
  secret="$(openssl rand -hex 32)"
  { grep -v -e '^NEWS_PASSWORD=' -e '^SECRET_KEY=' .env.example
    printf "NEWS_PASSWORD='%s'\nSECRET_KEY=%s\n" "$pw1" "$secret"; } > .env
  chmod 600 .env
  echo "✓ .env angelegt"
fi

mkdir -p data
echo "Bauen und starten (dauert beim ersten Mal 1–2 Minuten) ..."
git log -1 --format="%h vom %cd" --date=format:"%d.%m.%Y %H:%M" > newsstand/VERSION; docker compose up -d --build

mkdir -p "$HOME/.cache"
line="*/5 * * * * $DIR/scripts/auto-update.sh >> $HOME/.cache/newsstand-update.log 2>&1"
( crontab -l 2>/dev/null | grep -v 'newsstand/scripts/auto-update.sh' || true; echo "$line" ) | crontab -
echo "✓ Automatische Updates eingeschaltet (alle 5 Minuten wird nach Neuem in GitHub geschaut)"

echo
echo "Fertig. Öffne https://news.lehwald.de und melde dich mit deinem Passwort an."
