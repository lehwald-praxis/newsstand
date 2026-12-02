# Newsstand

Zeigt auf einen Blick, wo auf beobachteten Websites neue Beiträge erschienen sind – als Kacheln mit Artikelbild.
Läuft auf dem Praxis-Server unter **https://news.lehwald.de**, getrennt vom Praxis-Hub.

- Quellen auf der Seite unter „Quellen verwalten“ hinzufügen oder entfernen
- Geprüft wird alle 6 Stunden und auf Knopfdruck („Jetzt prüfen“)
- Gelesenes wandert ins Archiv („wieder neu“ holt es zurück); gilt auf allen Geräten
- Gefunden wird ein Beitrag über den RSS-Feed der Seite oder, wenn es keinen gibt, über die Beitragsliste auf der Seite

## Einrichtung (einmalig)

1. **Adresse anlegen:** IONOS → Domains & SSL → lehwald.de → DNS → Eintrag hinzufügen:
   Typ **A**, Hostname **news**, Ziel: dieselbe IP wie bei `praxis`. Es kann bis zu einer Stunde dauern, bis die Adresse wirkt.
2. **Praxis-Hub aktualisieren** (der Hub bekommt dabei die Weiterleitung für news.lehwald.de):
   ```
   cd ~/praxis-hub && ./scripts/update.sh
   ```
3. **Newsstand holen und starten:**
   ```
   cd ~ && git clone https://github.com/lehwald-praxis/newsstand && cd newsstand && ./scripts/setup.sh
   ```
   Das Skript fragt nach einem Passwort (mind. 10 Zeichen), baut alles und schaltet die automatischen Updates ein.
4. https://news.lehwald.de öffnen, anmelden, unter „Quellen verwalten“ die erste Quelle eintragen.

## Betrieb

Alle Befehle im Ordner `~/newsstand`.

| Was | Befehl |
|---|---|
| Läuft alles? | `docker compose ps` |
| Was macht die Prüfung? | `docker compose logs --tail 50 newsstand-worker` |
| Neu starten | `docker compose restart` |
| Letzte Updates | `tail ~/.cache/newsstand-update.log` |
| Passwort ändern | `nano .env` (Zeile `NEWS_PASSWORD='…'`), dann `docker compose up -d` |
| Prüfintervall ändern | `nano .env` (`CHECK_INTERVAL_HOURS`), dann `docker compose up -d` |
| Automatische Updates aus | `crontab -e`, Zeile mit `auto-update.sh` löschen |
| Ganz entfernen | `docker compose down`, Ordner `~/newsstand` löschen, Zeile in `crontab -e` löschen |

**Automatische Updates:** Alle 5 Minuten schaut der Server, ob es in GitHub eine neue Version gibt, und startet sie.
Klappt das Bauen nicht, läuft die alte Version weiter (Vermerk im Update-Log).

**Daten:** liegen in `~/newsstand/data` (Datenbank und Bilder). Es sind keine Patientendaten; eine Sicherung ist nicht nötig –
im schlimmsten Fall sind die Quellen neu einzutragen.

## Für Entwickler

```
pip install -r requirements.txt pytest
python -m pytest -q
```
Aufbau: `newsstand/fetcher.py` (Abruf, Erkennung, Bilder), `worker.py` (Zeitplan), `web.py` (Flask, Login, JSON-API),
`static/app.js` + `style.css` (Oberfläche), Datenbank SQLite in `data/newsstand.db`.
