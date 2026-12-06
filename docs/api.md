# Lichterkette – Lokale API v1

Jede Lichterkette ist ein eigenständiges Gerät im WLAN. Die App findet alle Ketten per
mDNS/Bonjour und steuert sie direkt per HTTP/JSON. Es gibt keinen Server, keine Cloud
und keinen Broker.

## 1. Gerätesuche (mDNS / DNS-SD)

| Feld | Wert |
|---|---|
| Diensttyp | `_lichter._tcp` |
| Port | `80` |
| Hostname | `lichter-<letzte 6 Hex der ID>.local` |
| Instanzname | Name der Kette, z. B. `Fenster` |

TXT-Records:

| Key | Beispiel | Bedeutung |
|---|---|---|
| `id` | `a1b2c3d4e5f6` | Eindeutige Geräte-ID (WLAN-MAC, Hex) |
| `name` | `Fenster` | Anzeigename |
| `group` | `Wohnzimmer` | Gruppe (leer = keine) |
| `fw` | `0.1.0` | Firmware-Version |
| `api` | `1` | API-Version |
| `chain` | `single` / `antiparallel` | Kettentyp |

iOS: In der `Info.plist` müssen `NSLocalNetworkUsageDescription` und
`NSBonjourServices = ["_lichter._tcp"]` eingetragen sein.

## 2. Grundregeln

- Basis-URL: `http://<ip>/api/v1`
- Request- und Response-Bodies sind JSON (UTF-8), außer bei `POST /ota`.
- Maximale Body-Größe: 3 KB (außer OTA).
- **`GET`-Anfragen sind ohne Signatur erlaubt.** Alle `POST`/`PUT`-Anfragen müssen
  signiert sein (siehe Abschnitt 3). Ausnahme ist `POST /pair`.
- Gruppenbefehle schickt die App **parallel einzeln an jede Kette** (kein Multicast,
  weil iOS dafür eine Sonderberechtigung verlangt).
- Die Ketten sind im Light-Sleep. Rechne mit 0,1–1 s Antwortzeit und setze einen
  Timeout von mindestens 5 s mit einer Wiederholung.

### Fehlerformat

```json
{ "error": "unauthorized", "message": "bad signature" }
```

| HTTP | `error` | Bedeutung |
|---|---|---|
| 400 | `invalid_json`, `invalid_value`, `unknown_effect`, `unsupported_effect` | Ungültige Anfrage |
| 401 | `unauthorized` | Signatur fehlt/falsch, Zeit außerhalb des Fensters, Replay |
| 403 | `pairing_closed` | Kopplung nicht erlaubt |
| 413 | `too_large` | Body zu groß |
| 500 | `internal` | Interner Fehler |

## 3. Authentifizierung

### 3.1 Koppeln (Pairing)

Die App erzeugt **einen** zufälligen 32-Byte-Schlüssel pro Benutzer bzw. Haushalt und
verwendet ihn für alle Ketten. Er wird im Keychain/Keystore gespeichert und kann per
QR-Code auf ein weiteres Handy übertragen werden.

```
POST /api/v1/pair            (ohne Signatur)
{ "key": "<64 Hex-Zeichen>" }
→ 200 { "paired": true }
→ 403 { "error": "pairing_closed" }
```

Koppeln ist nur möglich, wenn
- die Kette **noch keinen Schlüssel** hat, **oder**
- das **Kopplungsfenster offen** ist:
  - 10 Minuten lang nach der WLAN-Einrichtung per Bluetooth,
  - 5 Minuten lang nach einem Dreifachklick auf den Taster (die Kette blinkt 3×).

Bei einem Werksreset (Taster ≥ 10 s) werden die WLAN-Daten **und** der Schlüssel gelöscht.

> Der Schlüssel wird beim Koppeln unverschlüsselt im WLAN übertragen. Er ist dann
> nur durch die WPA2/WPA3-Verschlüsselung des WLANs geschützt. Das ist für v1 akzeptiert.

### 3.2 Signierte Anfragen

Header:

| Header | Inhalt |
|---|---|
| `X-LK-Time` | Aktuelle Unix-Zeit in **Millisekunden** (Dezimalzahl) |
| `X-LK-Sig` | `hex(HMAC-SHA256(key, message))`, 64 Zeichen, Kleinbuchstaben |

```
message = METHOD + "\n" + PATH + "\n" + X-LK-Time + "\n" + BODY
```

- `METHOD` in Großbuchstaben (`POST`, `PUT`).
- `PATH` genau wie gesendet, z. B. `/api/v1/state` (inklusive Query-String, falls vorhanden).
- `BODY` sind die exakt gesendeten Bytes. Bei leerem Body ist das ein leerer String.

Die Kette prüft:
1. **Signatur.** Der Vergleich erfolgt in konstanter Zeit.
2. **Zeitfenster:** Weicht `X-LK-Time` mehr als ±30 s von der Uhr der Kette ab, wird die
   Anfrage abgelehnt. Hat die Kette noch keine Uhrzeit (kein NTP), übernimmt sie die
   Zeit aus der **ersten gültig signierten** Anfrage.
3. **Replay:** Eine bereits gesehene Signatur wird abgelehnt.

Ungekoppelte Ketten akzeptieren in Entwicklungs-Builds (`CONFIG_LK_AUTH_ALLOW_UNPAIRED=y`)
auch unsignierte Anfragen. Das ist der Standard für v1, damit `curl`-Tests funktionieren.

## 4. Endpunkte

### `GET /api/v1/info`

```json
{
  "id": "a1b2c3d4e5f6",
  "name": "Fenster",
  "group": "Wohnzimmer",
  "fw": "0.1.0",
  "api": 1,
  "chain": "single",
  "paired": true,
  "pairing_open": false,
  "time_synced": true,
  "rssi": -61,
  "uptime_s": 86400
}
```

### `GET /api/v1/state`

```json
{
  "on": true,
  "brightness": 40,
  "effect": { "type": "breathe", "period_ms": 4000, "start": 1764950400000 },
  "battery": {
    "mv": 2540,
    "pct": 52,
    "usb": false,
    "charging": false,
    "full": false,
    "low": false,
    "mah": 1040,
    "capacity_mah": 2000,
    "ma": -21,
    "runtime_min": 2970,
    "runtime_max_min": 940,
    "runtime_off_min": 9890
  }
}
```

| Feld | Bedeutung |
|---|---|
| `brightness` | 0–100, wahrgenommene Helligkeit (Gamma-korrigiert) |
| `battery.mv` | Spannung der 2 NiMH-Zellen in Reihe (mV), unter Last kompensiert |
| `battery.pct` | 0–100 aus einem Software-Coulomb-Zähler (LED-Last, Grundverbrauch, Ladestrom), mit der Spannung abgeglichen |
| `battery.usb` | USB-Kabel steckt |
| `battery.charging` | Ladestrom fließt |
| `battery.full` | USB steckt, Laden beendet (LTC4060 fertig oder Ladelimit der Firmware) |
| `battery.low` | Unter `low_mv`; Helligkeit ist dann auf 30 % begrenzt |
| `battery.mah` | Restladung laut Coulomb-Zähler (mAh) |
| `battery.capacity_mah` | Eingestellte Kapazität einer Zelle (siehe `config`) |
| `battery.ma` | Akkustrom: positiv = lädt, negativ = entlädt (geschätzt), 0 = USB und Laden beendet |
| `battery.runtime_min` | Geschätzte Restlaufzeit in Minuten mit der aktuellen Einstellung (Helligkeit, Effekt, an/aus), ohne USB |
| `battery.runtime_max_min` | … bei 100 % konstant |
| `battery.runtime_off_min` | … mit LEDs aus (WLAN bleibt erreichbar). Deep-Sleep über den Taster hält viel länger. |
| `battery.charge_min` | Nur beim Laden: geschätzte Minuten bis voll |

Die Schätzungen (ab Firmware 0.2) rechnen mit dem mittleren LED-Tastverhältnis über eine ganze
Effektperiode, dem Grundverbrauch und dem Wirkungsgrad des Aufwärtswandlers. Die Zeiten sind
Richtwerte. Fehlt ein Feld, ist der Wert unbekannt.

### `POST /api/v1/state` (signiert)

Alle Felder sind optional. Nur die angegebenen Felder werden geändert.

```json
{
  "on": true,
  "brightness": 60,
  "transition_ms": 800,
  "effect": { "type": "alternate", "period_ms": 3000, "start": 1764950400000 }
}
```

| Feld | Bereich | Standard |
|---|---|---|
| `on` | bool | – |
| `brightness` | 0–100 | – |
| `transition_ms` | 0–10000 | 400 |
| `effect.type` | siehe unten | – |
| `effect.period_ms` | 200–600000 | 4000 (`blink`: 1000) |
| `effect.start` | Unix-ms | Zeitpunkt des Empfangs |

**Effekte:**

| `type` | Beschreibung | Kettentyp |
|---|---|---|
| `static` | Konstantes Licht | alle |
| `breathe` | Sanftes Auf- und Abdimmen | alle |
| `blink` | An/Aus, 50 % Tastverhältnis | alle |
| `alternate` | Die beiden LED-Hälften blenden gegeneinander über | nur `antiparallel` |

**Synchronisation:** Schickt die App an mehrere Ketten denselben Effekt mit **derselben
`start`-Zeit**, laufen sie im Gleichtakt. Voraussetzung ist, dass alle Ketten
`time_synced = true` haben. Jede Kette berechnet ihre Phase als
`(jetzt − start) mod period_ms`.

Antwort: der neue Zustand im Format von `GET /state`.

### `GET /api/v1/config`

```json
{
  "name": "Fenster",
  "group": "Wohnzimmer",
  "chain": "single",
  "tz": "CET-1CEST,M3.5.0,M10.5.0/3",
  "low_mv": 2300,
  "cutoff_mv": 2100,
  "capacity_mah": 2000
}
```

### `PUT /api/v1/config` (signiert)

Teilweise Aktualisierung, gleiche Felder wie oben.

| Feld | Bereich | Bedeutung |
|---|---|---|
| `name` | 1–31 Zeichen | Anzeigename (wird auch per mDNS angekündigt) |
| `group` | 0–31 Zeichen | Gruppe |
| `chain` | `single` / `antiparallel` | Kettentyp |
| `tz` | POSIX-TZ, ≤ 63 Zeichen | Zeitzone für die Timer |
| `low_mv` | 2100–2600 | Ab hier (2 Zellen): Warnung und Helligkeit begrenzt auf 30 % |
| `cutoff_mv` | 1900–2400, < `low_mv` | Ab hier: Abschalten und Deep-Sleep, bis USB eingesteckt wird |
| `capacity_mah` | 500–3000 | Kapazität einer Zelle (steht auf dem Akku). Für % und Laufzeit; der %-Wert bleibt beim Ändern erhalten |

Antwort: die vollständige Konfiguration.

### `GET /api/v1/timers`

```json
{
  "timers": [
    {
      "enabled": true,
      "days": [1, 2, 3, 4, 5, 6, 7],
      "on": "17:00",
      "off": "23:00",
      "brightness": 60,
      "effect": { "type": "static" }
    }
  ]
}
```

- Maximal 8 Timer.
- `days`: ISO-Wochentage, 1 = Montag … 7 = Sonntag. Gemeint ist der Tag, an dem
  **eingeschaltet** wird.
- Liegt `off` vor `on`, geht der Timer über Mitternacht (z. B. `22:00`–`02:00`).
- Startet die Kette neu, während ein Timer-Fenster aktiv ist, schaltet sie sich ein.
- Timer-Effekte starten zur vollen Minute. Dadurch laufen mehrere Ketten automatisch
  synchron.

### `PUT /api/v1/timers` (signiert)

Ersetzt die gesamte Liste. Body im selben Format wie `GET`. Antwort: die gespeicherte Liste.

### `POST /api/v1/identify` (signiert)

Die Kette blinkt 3× und kehrt danach in den vorherigen Zustand zurück.
Antwort: `{ "ok": true }`

### `POST /api/v1/reboot` (signiert)

Antwort: `{ "ok": true }`. Danach startet die Kette nach ca. 0,5 s neu.

### `POST /api/v1/wifi/reset` (signiert)

Werksreset: löscht die WLAN-Daten und den Schlüssel und startet neu im
Bluetooth-Einrichtungsmodus. Antwort: `{ "ok": true }`

### `POST /api/v1/ota` (signiert)

Firmware-Update. Der Body ist die rohe `.bin`-Datei (`Content-Type: application/octet-stream`).
Die Signatur wird wie üblich über den **gesamten** Binär-Body berechnet. Die Kette
schreibt während des Empfangs, prüft am Ende Signatur und Image und startet dann neu.
Läuft die neue Firmware nicht hoch, also ohne WLAN-Verbindung, wird beim nächsten Neustart
automatisch die alte Version gestartet (Rollback).

Antwort: `{ "ok": true, "reboot": true }`

## 5. Ersteinrichtung (Bluetooth)

Eine neue Kette ohne WLAN-Daten startet im Einrichtungsmodus:

- BLE-Name: `LK_<letzte 6 Hex der ID>`
- Protokoll: Espressif Unified Provisioning, **Security 1**
- Proof of Possession (PoP): `CONFIG_LK_PROV_POP` (Standard `lichterkette`)

Ablauf in der App:
1. BLE-Scan nach `LK_*`
2. Mit PoP verbinden und die WLAN-Liste abrufen
3. SSID und Passwort senden
4. Die Kette verbindet sich und startet neu. Danach ist das Kopplungsfenster 10 min offen.
5. Per mDNS suchen, `POST /pair` mit dem Haushaltsschlüssel senden
6. `PUT /config` mit Name und Gruppe

## 6. Taster

| Aktion | Funktion |
|---|---|
| Kurz | An/Aus |
| Doppelklick | Akkustand: 1–5× Blinken (je 20 %) |
| Dreifachklick | Kopplungsfenster 5 min öffnen (blinkt 3×) |
| 1–3 s | Nächster Effekt |
| 3–10 s | Aus (Deep-Sleep); ein Tastendruck schaltet wieder ein |
| ≥ 10 s | Werksreset (WLAN + Schlüssel) |
