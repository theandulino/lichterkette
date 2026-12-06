# Nutzungsstatistik (opt-in)

Kleiner Cloudflare Worker, der zählt, wie viele App-Installationen aktiv sind. Die App fragt
beim ersten Start, ob sie anonyme Statistik senden darf. Nur bei „Ja“ schickt sie **einmal am
Tag** diesen Ping:

```json
{"id": "3f9c…(32 Hex, zufällig)", "app": "0.2.0", "platform": "android", "chains": 3, "fw": ["0.2.0"]}
```

Keine Namen, keine WLAN-Daten, keine Geräte-IDs der Ketten. Der Worker speichert nur diese Felder
und das Datum, **nicht die IP-Adresse** (Workers-Logs sind abgeschaltet). Rohdaten älter als
400 Tage löscht ein täglicher Cron-Job. Details für Nutzer: [docs/datenschutz.md](../docs/datenschutz.md).

Ohne Worker bzw. ohne `TELEMETRY_URL` beim App-Build ist die Funktion komplett aus: keine Frage,
kein Ping.

## Einrichten (einmalig, kostenlos im Free-Plan)

Voraussetzung: [Node.js](https://nodejs.org) und ein Cloudflare-Konto.

```powershell
cd telemetry
npx wrangler login
npx wrangler d1 create lichterkette-telemetry      # ausgegebene database_id in wrangler.toml eintragen
npx wrangler d1 execute lichterkette-telemetry --remote --file schema.sql
npx wrangler secret put STATS_TOKEN                # langes Zufallspasswort für die Auswertung
npx wrangler deploy                                # gibt die URL aus, z. B. https://lichterkette-telemetry.<name>.workers.dev
```

Dann die URL in die App bauen:

- **GitHub-Release:** Repo → Settings → Secrets and variables → Actions → **Variables** →
  `TELEMETRY_URL` = die Worker-URL. Die Workflows bauen sie automatisch ein.
- **Lokal:** `flutter build apk --release --dart-define=TELEMETRY_URL=https://…workers.dev`

## Auswerten

```powershell
$env:LK_STATS_TOKEN = "<STATS_TOKEN>"
python tools/stats.py --telemetry https://lichterkette-telemetry.<name>.workers.dev
```

Zeigt aktive Installationen (30 Tage, pro Tag, pro Monat), Anzahl Ketten, App- und
Firmware-Versionen und Plattformen. Ohne `--telemetry` zeigt `stats.py` nur die
Download-Zahlen der GitHub-Releases.

Free-Plan-Grenzen: 100 000 Anfragen und 100 000 D1-Schreibvorgänge pro Tag. Das reicht für
sehr viele Installationen (1 Ping pro Installation und Tag).
