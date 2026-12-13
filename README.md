# Lichterkette

Akku-Lichterkette mit ESP32-C6. Alle Ketten im WLAN lassen sich über **eine** App
(Android + iOS) steuern: an/aus, dimmen, Effekte, Timer und Akkustand. Es gibt keinen
Server und keine Cloud.

- **Hardware:** eigene Platine (25 × 15 mm, 4 Lagen) im originalen Batteriekasten, 2× NiMH AA, Laden über USB-C
- **Firmware:** ESP-IDF, WLAN mit automatischem Light-Sleep, lokale HTTP/JSON-API, mDNS
- **App:** Flutter (Android + iOS), siehe [app/README.md](app/README.md); dazu `tools/lkctl.py` (Kommandozeile)

## Struktur

```
docs/api.md      Schnittstellen-Spezifikation (Grundlage für Firmware und App)
firmware/        ESP-IDF-Projekt für den ESP32-C6
hardware/        KiCad-Projekte (Lichterkette + Programmierboard), Fertigungsdaten für JLCPCB
tools/lkctl.py   Ketten per Kommandozeile steuern, koppeln, OTA
tools/emulator.py  Emulierte Ketten (API + mDNS + Webansicht) zum Testen ohne Hardware
tools/arduino_led/  Arduino-Uno-Sketch: echte LEDs am Emulator (--arduino)
tools/stats.py   Nutzungszahlen: Release-Downloads und anonyme App-Statistik
telemetry/       Statistik-Server (Python, für den eigenen VPS) für die freiwillige, anonyme App-Statistik
app/             Flutter-App (Android + iOS)
```

## Firmware bauen

Die Firmware baut lokal mit **ESP-IDF v5.5** fehlerfrei (Binary ca. 1,4 MB, 24 % Reserve in der OTA-Partition).

**Einmalige Einrichtung unter Windows** (ESP-IDF verträgt keine Leerzeichen im Pfad):

```powershell
git clone -b v5.5 --depth 1 --recursive --shallow-submodules https://github.com/espressif/esp-idf.git C:\esp\esp-idf
$env:IDF_TOOLS_PATH = "C:\esp\tools"; C:\esp\esp-idf\install.ps1 esp32c6    # mit Python 3.10 im PATH
cmd /c mklink /J C:\esp\lk "<Pfad zu diesem Repo>"
```

Danach:

```powershell
.\firmware\idf.ps1 build
.\firmware\idf.ps1 -p COM5 flash monitor
```

### Manuell (Linux/macOS)

Voraussetzung: [ESP-IDF v5.5](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32c6/get-started/)

```powershell
cd firmware
idf.py set-target esp32c6
idf.py menuconfig     # Lichterkette -> Pins, Akku; zum Testen ggf. feste WLAN-Daten
idf.py build
idf.py -p COM5 flash monitor   # Programmierboard (USB-UART) über die Pogo-Pads
```

Die Platine hat eine reine Lade-USB-C-Buchse ohne Datenleitungen (Platz). Das **erste** Flashen
läuft über das Programmierboard (`hardware/programmer`) und die 6 Pogo-Pads an der Unterseite;
Reset und Bootmodus schaltet es automatisch. Alle weiteren Updates laufen per WLAN
(`python tools/lkctl.py <kette> ota <datei.bin>`).

Zum Entwickeln reicht ein **ESP32-C6-DevKitC-1** oder **Seeed XIAO ESP32-C6**. Die Pins
lassen sich unter `menuconfig → Lichterkette → Pins` anpassen.

Ein **klassisches ESP32-Board** (WROOM-32, DevKitC) geht auch, mit eigenem Build-Ordner und den
Einstellungen aus [`firmware/sdkconfig.defaults.esp32`](firmware/sdkconfig.defaults.esp32):
Kette an GPIO 21 → 47 Ω → LED +, LED − → GPIO 22, BOOT-Taste = Taster, feste Akkuspannung 2,6 V
(kein Akku nötig). Einmalig `C:\esp\esp-idf\install.ps1 esp32` (Xtensa-Compiler), dann:

```powershell
$env:LK_TARGET = "esp32"
.\firmware\idf.ps1 -p COM3 flash monitor
```

WLAN-Daten bekommt die Kette per Bluetooth, z. B. mit der App **„ESP BLE Provisioning“** von Espressif
(Proof of Possession: `lichterkette`).

Bei jedem Push baut GitHub Actions die Firmware (`.github/workflows/firmware.yml`).

## Emulator (ohne Hardware testen)

`tools/emulator.py` verhält sich im Netz wie echte Ketten mit der Firmware: dieselbe API inkl. Koppeln und
Signaturprüfung, mDNS-Ankündigung als `_lichter._tcp` (die App findet ihn im WLAN), simulierter Akku
(2× NiMH, Laden über „USB“), Taster und Timer. Jede emulierte Kette hat eine Webseite mit animierter Kette.

```powershell
python tools/emulator.py --count 3 --group Wohnzimmer             # 3 Ketten auf Port 8080-8082
python tools/emulator.py --chain antiparallel --speed 60           # Akku 60x schneller
```

Danach im Browser `http://<PC-IP>:8080/` öffnen und die App starten (Handy im selben WLAN).
Windows fragt beim ersten Start, ob Python ins Netzwerk darf: „Private Netzwerke“ erlauben.

![Emulator](docs/emulator.jpg)

### Echte LEDs am Arduino Uno

Der Emulator kann das Licht einer Kette auf echten LEDs abspielen, mit derselben 2-kHz-PWM,
Gamma-Kurve, Überblendung und antiparallelen Ansteuerung wie die Firmware (Timer1, Pin 9 = Hälfte A,
Pin 10 = Hälfte B, die Zeitfenster überlappen nie).

1. Sketch [`tools/arduino_led/arduino_led.ino`](tools/arduino_led/arduino_led.ino) mit der Arduino IDE auf den Uno laden.
2. Anschluss: **Pin 9 → 100 Ω → LED +**, **LED − → Pin 10** (einzelne LED: 220 Ω).
3. Arduino IDE schließen (sie blockiert sonst den COM-Port), dann:

```powershell
python -m pip install pyserial                                   # einmalig
python tools/emulator.py --arduino COM3                          # COM-Port siehe Arduino IDE / Geräte-Manager
python tools/emulator.py --arduino COM3 --chain antiparallel     # zweiadrige Kette, die in beiden Polungen leuchtet
python tools/emulator.py --count 3 --arduino COM3 --arduino-chain 2   # Arduino spielt die 2. Kette ab
```

Ohne Daten (Emulator beendet) gehen die LEDs nach 2 s aus. Zum Testen ohne Emulator im Seriellen
Monitor (115200 Baud, „Neue Zeile“) z. B. `10000 0` (voll an) oder `500 0` (schwach) senden.

## Steuern ohne App

```powershell
python tools/lkctl.py genkey                              # Haushaltsschlüssel (einmalig)
python tools/lkctl.py lichter-xxxxxx.local pair           # Kette im Kopplungsfenster (Dreifachklick)
python tools/lkctl.py lichter-xxxxxx.local on --brightness 40
python tools/lkctl.py lichter-xxxxxx.local effect breathe --period 3000
python tools/lkctl.py lichter-xxxxxx.local state          # inkl. Akkustand
```

Sobald eine Kette gekoppelt ist, müssen alle `POST`/`PUT`-Anfragen signiert sein
(siehe [docs/api.md](docs/api.md#3-authentifizierung)); `lkctl` erledigt das automatisch.

## Taster

| Aktion | Funktion |
|---|---|
| Kurz | An/Aus |
| Doppelklick | Akkustand (1–5× Blinken) |
| Dreifachklick | Kopplungsfenster 5 min |
| 1–3 s | Nächster Effekt |
| 3–10 s | Aus (Deep-Sleep, ersetzt den Schiebeschalter); kurzer Druck schaltet wieder ein |
| ≥ 10 s | Werksreset |

## Nutzungszahlen

```powershell
python tools/stats.py                       # Downloads pro Release (APK, Firmware)
```

Die App kann zusätzlich eine **freiwillige, anonyme** Statistik senden (aktive Installationen,
Anzahl Ketten, Versionen). Sie ist aus, bis ein eigener Server eingerichtet ist, und fragt die
Nutzer vorher um Erlaubnis. Einrichtung: [telemetry/README.md](telemetry/README.md),
Datenschutz-Hinweis: [docs/datenschutz.md](docs/datenschutz.md).

## Lizenz

- **Software** (Firmware, App, Tools, Doku, Generator-Skripte): [MIT](LICENSE)
- **Hardware** (KiCad-Projekte, Fertigungsdaten in `hardware/`): [CERN-OHL-P-2.0](hardware/LICENSE), siehe [hardware/NOTICE](hardware/NOTICE)

Nachbauen, ändern und weitergeben ist erlaubt, auch kommerziell. Bedingung ist, dass der
Copyright- und Lizenzhinweis erhalten bleibt. Es gibt keine Gewährleistung: Nachbau und Laden der
Akkus erfolgen auf eigene Verantwortung.
