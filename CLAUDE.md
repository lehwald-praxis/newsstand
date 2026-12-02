# Newsstand – Hinweise für Claude

Franks privater Website-Beobachter (Inhaber der Physiopraxis Hand in Hand). Frank ist kein Entwickler.
Läuft auf demselben IONOS-Server wie der Praxis-Hub (`~/praxis-hub`, Repo lehwald-praxis/praxis-hub),
aber bewusst getrennt: eigene Container, eigenes Netzwerk `newsstand`, das nur der Caddy des Hubs mitbenutzt
(Site-Block `news.lehwald.de` im Caddyfile des Hubs → `newsstand-web:8000`). Keine Verbindung zur Hub-Datenbank.

## Regeln
- Oberfläche und Texte auf Deutsch, Du-Form, kurz.
- **Push auf `main` geht innerhalb von 5 Minuten live** (Cron `scripts/auto-update.sh`). Vorher immer `python -m pytest -q`.
  Frank hat zugestimmt, dass kleine Änderungen direkt auf `main` gehen; größere Umbauten als Pull-Request.
- Daten vom Netz sind nie Markup: im Frontend alles über `esc()`; CSP erlaubt nur eigene Skripte/Stile/Bilder.
- Abrufe nur an öffentliche Adressen (`fetcher._check_host`), damit nichts Internes auf dem Server erreichbar ist.
- Farben: Akzent Hand-in-Hand-Orange #EE7000, Kopfband #16130f.
- Compose-Dienste heißen `newsstand-web`/`newsstand-worker` – nie `web`, `db`, `worker`: Caddy des Hubs teilt das Netzwerk
  und löst Dienstnamen dort auf (am 02.12.2026 landete praxis.lehwald.de deshalb kurz beim Newsstand).
- Schema-Änderungen an SQLite rückwärtsverträglich (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE … ADD COLUMN` mit Prüfung).
