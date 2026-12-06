# Nutzungsstatistik (opt-in)

Kleiner Server (`server.py`, nur Python-Standardbibliothek + SQLite), der zählt, wie viele
App-Installationen aktiv sind. Läuft auf einem eigenen Server hinter nginx.

Die App fragt beim ersten Start, ob sie anonyme Statistik senden darf. Nur bei „Ja“ schickt sie
**einmal am Tag** diesen Ping:

```json
{"id": "3f9c…(32 Hex, zufällig)", "app": "0.2.0", "platform": "android", "chains": 3, "fw": ["0.2.0"]}
```

Keine Namen, keine WLAN-Daten, keine Geräte-IDs der Ketten. Der Server speichert nur diese
Felder und das Datum, **nicht die IP-Adresse**: `server.py` schreibt keine Zugriffsprotokolle,
und in nginx ist `access_log off` gesetzt. Rohdaten älter als 400 Tage werden täglich gelöscht.
Details für Nutzer: [docs/datenschutz.md](../docs/datenschutz.md).

Ohne `TELEMETRY_URL` beim App-Build ist die Funktion komplett aus: keine Frage, kein Ping.

| Datei | Zweck |
|---|---|
| `server.py` | Statistik-Server (`POST /v1/ping`, `GET /v1/stats` mit Passwort) |
| `lichterkette-telemetry.service` | systemd-Dienst (eigener Benutzer, abgeschottet) |
| `nginx.conf` | nginx-Seite für eine eigene Subdomain (HTTPS, Rate-Limit, keine Logs) |

## Aktueller Betrieb

Läuft auf dem Hetzner-VPS unter **https://lichterkette.infinisync.at** (eigene Subdomain, DNS-Eintrag
ohne Cloudflare-Proxy, Zertifikat von Let's Encrypt mit automatischer Verlängerung).
Das Passwort für `/v1/stats` steht auf dem Server in `/etc/lichterkette-telemetry.env`.

## Einrichten auf dem Server (Debian/Ubuntu, einmalig)

Voraussetzung: nginx mit HTTPS für deine Domain läuft schon, `python3` ist installiert
(bei Debian/Ubuntu Standard).

Vom PC aus die Dateien hochladen (`<server>` = dein SSH-Login, z. B. `root@deine-domain.at`):

```powershell
scp telemetry/server.py telemetry/lichterkette-telemetry.service telemetry/nginx.conf <server>:/tmp/
```

Auf dem Server:

```bash
sudo install -D -m 644 /tmp/server.py /opt/lichterkette-telemetry/server.py
sudo install -m 644 /tmp/lichterkette-telemetry.service /etc/systemd/system/

# Passwort für die Auswertung (gut aufheben, z. B. im Passwortmanager)
echo "LK_STATS_TOKEN=$(openssl rand -hex 24)" | sudo tee /etc/lichterkette-telemetry.env
sudo chmod 600 /etc/lichterkette-telemetry.env

sudo systemctl daemon-reload
sudo systemctl enable --now lichterkette-telemetry
systemctl status lichterkette-telemetry --no-pager      # sollte "active (running)" zeigen
```

Dann eine Subdomain anlegen (DNS: A-Eintrag auf die Server-IP; bei Cloudflare **„DNS only“**,
sonst laufen alle Pings über Cloudflare) und `/tmp/nginx.conf` als eigene Seite einrichten. Die
Schritte stehen oben in der Datei: Rate-Limit-Zone anlegen, HTTP-Block aktivieren, Zertifikat mit
`certbot certonly --webroot` holen, HTTPS-Block aktivieren, dann:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

Test vom PC aus (muss `204` liefern):

```powershell
curl.exe -s -o NUL -w "%{http_code}" -X POST -d '{\"id\":\"00000000000000000000000000000000\",\"app\":\"0.0.0\",\"platform\":\"android\",\"chains\":0,\"fw\":[]}' https://<domain>/v1/ping
```

## URL in die App bauen

- **GitHub-Release:** Repo → Settings → Secrets and variables → Actions → **Variables** →
  `TELEMETRY_URL` = `https://lichterkette.infinisync.at`. Die Workflows bauen sie automatisch ein.
- **Lokal:** `flutter build apk --release --dart-define=TELEMETRY_URL=https://lichterkette.infinisync.at`

## Auswerten

```powershell
$env:LK_STATS_TOKEN = "<Passwort aus /etc/lichterkette-telemetry.env>"
python tools/stats.py --telemetry https://lichterkette.infinisync.at
```

Zeigt aktive Installationen (30 Tage, pro Tag, pro Monat), Anzahl Ketten, App- und
Firmware-Versionen und Plattformen. Ohne `--telemetry` zeigt `stats.py` nur die
Download-Zahlen der GitHub-Releases.

## Update und Backup

- Neue `server.py`: wieder nach `/opt/lichterkette-telemetry/` kopieren, dann
  `sudo systemctl restart lichterkette-telemetry`.
- Die Daten liegen in `/var/lib/lichterkette-telemetry/telemetry.db` (SQLite).
