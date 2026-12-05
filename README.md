# Lichterkette

Akku-Lichterkette mit ESP32-C6. Alle Ketten im WLAN lassen sich über **eine** App
(Android + iOS) steuern: an/aus, dimmen, Effekte, Timer und Akkustand. Es gibt keinen
Server und keine Cloud.

- **Hardware:** eigene Platine (25 × 15 mm) im originalen Batteriekasten, 2× NiMH AA, Laden über USB-C
- **Firmware:** ESP-IDF, WLAN mit automatischem Light-Sleep, lokale HTTP/JSON-API, mDNS
- **App:** Flutter (folgt)

## Struktur

```
docs/api.md      Schnittstellen-Spezifikation (Grundlage für Firmware und App)
firmware/        ESP-IDF-Projekt für den ESP32-C6
hardware/        Hardware-Konzept, später KiCad
app/             Flutter-App (folgt)
```

## Firmware bauen

Voraussetzung: [ESP-IDF v5.5](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32c6/get-started/)

```powershell
cd firmware
idf.py set-target esp32c6
idf.py menuconfig     # Lichterkette -> Pins, Akku; zum Testen ggf. feste WLAN-Daten
idf.py build
idf.py -p COM5 flash monitor   # USB-UART-Adapter (3,3 V) an die Pads TXD0/RXD0/GND/3V3
```

Die Platine hat eine reine Lade-USB-C-Buchse ohne Datenleitungen (Platz). Das **erste** Flashen
läuft über die UART-Pads: BOOT auf GND halten und dabei EN kurz auf GND ziehen (Reset).
Alle weiteren Updates laufen per WLAN (`POST /api/v1/ota`).

Zum Entwickeln reicht ein **ESP32-C6-DevKitC-1** oder **Seeed XIAO ESP32-C6**. Die Pins
lassen sich unter `menuconfig → Lichterkette → Pins` anpassen.

Bei jedem Push baut GitHub Actions die Firmware (`.github/workflows/firmware.yml`).

## Schnelltest mit curl (ungekoppelte Kette)

```powershell
curl http://lichter-xxxxxx.local/api/v1/state
curl -X POST http://lichter-xxxxxx.local/api/v1/state -d '{\"on\":true,\"brightness\":40}'
curl -X POST http://lichter-xxxxxx.local/api/v1/state -d '{\"effect\":{\"type\":\"breathe\",\"period_ms\":3000}}'
```

Sobald eine Kette gekoppelt ist, müssen alle `POST`/`PUT`-Anfragen signiert sein
(siehe [docs/api.md](docs/api.md#3-authentifizierung)).

## Taster

| Aktion | Funktion |
|---|---|
| Kurz | An/Aus |
| Doppelklick | Akkustand (1–5× Blinken) |
| Dreifachklick | Kopplungsfenster 5 min |
| 1–3 s | Nächster Effekt |
| 3–10 s | Aus (Deep-Sleep, ersetzt den Schiebeschalter); kurzer Druck schaltet wieder ein |
| ≥ 10 s | Werksreset |
