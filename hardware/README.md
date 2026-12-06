# Hardware (Stand v0.3, Variante A: LTC4060 schlank, 25 × 15 mm beidseitig)

Die Platine (**max. 25 × 15 mm, beidseitig bestückt**) sitzt im Elektronikfach des originalen
Batteriekastens. Die **2× NiMH-AA-Akkus bleiben im Originalfach**.

- **Schaltplan:** [`lichterkette.kicad_sch`](lichterkette.kicad_sch) (KiCad 10), Vorschau: [`lichterkette.svg`](lichterkette.svg)
- **Erzeugt von:** [`tools/gen_schematic.py`](tools/gen_schematic.py). Änderungen bitte dort machen und neu erzeugen:

```powershell
python hardware/tools/gen_schematic.py
& "C:\Program Files\KiCad\10.0\bin\kicad-cli.exe" sch erc hardware/lichterkette.kicad_sch
```

## Platzierungsstudie (25 × 15 mm, 4 Lagen, beidseitig)

[`lichterkette.kicad_pcb`](lichterkette.kicad_pcb) wird von [`tools/gen_pcb.py`](tools/gen_pcb.py) erzeugt:
Umriss, 4 Lagen, JLCPCB-taugliche Regeln, alle Footprints mit Netzen, **automatisch gepackt, nicht geroutet**.

```powershell
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/tools/gen_pcb.py 0.3   # Abstand zwischen Courtyards in mm
```

| Abstand zwischen Bauteilen | 0402 + 2-mm-Pads | **0201 + 1,5-mm-Pads** |
|---|---|---|
| 0 mm | passt | passt |
| 0,2 mm | 6 Teile passen nicht | passt |
| 0,3 mm | 12 Teile passen nicht | **passt (oben 82 %, unten 74 %)**, DRC ohne Verstöße |

| Oberseite | Unterseite |
|---|---|
| ![oben](preview/pcb_top.png) | ![unten](preview/pcb_bottom.png) |

Die Bauteile sind **nach Funktion gruppiert** (Zonen in `tools/gen_pcb.py`), noch **nicht geroutet**.

Feste Positionen, **beim Blick auf die Unterseite**: LED-Pads oben links, Seitentaster (Panasonic EVQ-P7A) oben
rechts mit dem Stößel bündig zum oberen Rand. Oberseite: ESP32-C6-MINI-1U links, USB-C rechts.
Flashen über 6 Pogo-Pads (J4, 2 × 3, 1,27 mm) an der Unterseite, Gegenstück ist das Programmierboard.

## Routing (Freerouting)

Beide Platinen werden mit [Freerouting](https://github.com/freerouting/freerouting) **v2.6.0 (CLI, Windows)**
geroutet. Das Skript [`tools/route.py`](tools/route.py) setzt Netzklassen (Leistung breiter), legt einen
0,35-mm-Sperrrand an der Platinenkante an, exportiert Specctra-DSN, routet, importiert das Ergebnis,
füllt GND-Flächen und lässt die DRC laufen.

```powershell
$env:FREEROUTING = "C:\Pfad\zu\freerouting-cli.exe"
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/tools/gen_pcb.py 0.3          # Platzierung neu
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/tools/route.py main 100
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/tools/finish_route.py main     # Restverbindungen
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/tools/sync_paths.py hardware/lichterkette.kicad_pcb hardware/lichterkette.kicad_sch
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/programmer/gen_programmer_pcb.py
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/tools/route.py programmer 80
```

| | Lagen | Leiterbahn Signal / Leistung | Abstand | Via |
|---|---|---|---|---|
| Lichterkette | 4 | 0,15 / 0,3 mm | 0,15 mm | 0,45 / 0,2 mm (Leistung 0,55 / 0,25) |
| Programmierboard | 2 | 0,15 / 0,4 mm | 0,15 mm | 0,6 / 0,3 mm |

Restverbindungen, die Freerouting nicht schafft, verlegt [`tools/finish_route.py`](tools/finish_route.py)
(A*-Suche auf 0,05-mm-Raster über alle 4 Lagen, mit Via- und Bohrabstand). Kleinteile, die direkt an
IC-Pins gehören (Spule L1 an TPS63001, C2/R5/R6 am LTC4060), platziert `gen_pcb.py` gezielt dort (`ATTACH`).

**Stand:** Lichterkette und Programmierboard vollständig geroutet; ERC, DRC und Schaltplan-Parität ohne Fehler.

Autorouting ist ein Startpunkt: Vor der Bestellung die kritischen Stellen von Hand prüfen
(Buck-Boost-Schleife L1/U3/C5/C7/C8 kurz halten, Kupferfläche am Kollektor von Q1, Antennenkabel weg vom Akku).

## Programmierboard ([`programmer/`](programmer))

Separate kleine Platine (30 × 18 mm, 2 Lagen, einseitig) zum **ersten Flashen** über die 6 Pogo-Pads (J4)
an der Unterseite der Lichterkette. Danach laufen Updates per WLAN (OTA).

- USB-C mit Daten → **CH340C** (läuft mit 3,3 V, also 3,3-V-Pegel) → 470-Ω-Schutzwiderstände → Pogo-Pins
- **Auto-Reset** wie bei den ESP32-DevKits: DTR/RTS → 2× MMBT3904 → EN / BOOT (IO9). `idf.py flash` startet den Bootloader von selbst
- **AP2112K-3.3** versorgt den CH340C. **JP1** (Lötbrücke, offen) gibt 3,3 V an die Kette, falls sie ohne Akku geflasht werden soll
- **Pogo-Pins P50** (Ø 0,68 mm) im 1,27-mm-Raster, **gespiegelt**, damit sie von unten auf die Pads passen

| Pogo | Signal |
|---|---|
| 1 | +3V3 (nur über JP1) |
| 2 | GND |
| 3 | TXD0 der Kette → RXD CH340 |
| 4 | RXD0 der Kette ← TXD CH340 |
| 5 | EN |
| 6 | BOOT (IO9) |

![Programmierboard](preview/programmer_top.png)

```powershell
python hardware/programmer/gen_programmer.py
& "C:\Program Files\KiCad\10.0\bin\python.exe" hardware/programmer/gen_programmer_pcb.py
```

## Blockschaltbild

```
USB-C 5V ─┬─► LTC4060 VCC ─► SENSE ─► PNP BCX53 (E) ──(C)──► VCELL (Akku +, über PTC)
          │       DRIVE ───────────► PNP (B)                    │
          │       ~ACP ──► IO1   ~CHRG ──► IO2   ~SHDN ◄── 2N7002 ◄── IO4 (CHG_DIS)
          │       NTC ◄── 10k-NTC am Akku
          │
          └─► Schottky B5819W ─┐
                               ├─► VSYS ─► TPS63001 Buck-Boost ─► +3V3   (kein Schalter: Soft-Off)
VCELL ─► P-FET AO3401A ────────┘   (Gate = VBUS: mit USB aus, ohne USB an)
VCELL ─► 1M/1M ─► IO0 (ADC)

+3V3 ─► ESP32-C6-MINI-1U ─► IO21/22/23 ─► DRV8837 ─► R ─► LED-Kette
                          └► IO3 Taster, UART-Pads (Flashen), danach OTA
```

## Entscheidungen

| Block | Bauteil | Warum |
|---|---|---|
| Passive | 0201 (außer Leistungsteile) | Ohne 0201 passt die Platine nicht mit Luft fürs Routing |
| Lader | **LTC4060EDHC** (DFN-16) | NiMH-Lader mit −ΔV, Timer, NTC, Statusausgängen; läuft ohne Firmware |
| Ladestrom | **250 mA** (R_PROG 5,62 kΩ) | Datenblatt: brauchbar ab ca. 200 mA. Weniger Strom = weniger Wärme auf 25 × 15 mm |
| Timer | 1 nF → **8,8 h** | `t = 1,567e6 · R_PROG · C`; reicht für 2000 mAh von leer (≈ 2,4 Ah bei 250 mA) |
| Längstransistor | BCX53-16 (SOT-89) | Verlust typ. 0,65 W, max. 0,86 W (`I · (VBUS − VBAT)`). Braucht Kupferfläche am Kollektor |
| Ein/Aus | Soft-Off per Taster | Spart den Schiebeschalter (≈ 50 mm²). Aus = Deep-Sleep, ca. 60 µA → Akku hält Jahre |
| USB-C | GCT USB4135, 6 Pin, reines SMD | Spart ≈ 100 mm² (keine Durchsteckstifte). Nur Laden, keine Datenleitungen |
| Flashen | UART-Pads (Pogo-Pins) | Einmalig, danach per WLAN (OTA) |
| Kabel | SMD-Lötpads 2 × 2 mm | Akku, LED-Kette und NTC werden direkt angelötet |
| NTC | 10 k (B ≈ 3435) + R_HOT 4,7 k | R_HOT = R_NTC bei 45 °C (B3435: ca. 4,85 k). Laden nur zwischen 5 und 45 °C, Abbruch bei 55 °C. **Am Akku befestigen**, weg vom PNP |
| Auto-Recharge | aus (ARCT = GND) | Beim Laden versorgt USB die Last, der Akku entlädt sich dann nicht |
| Power-Path | Schottky + P-FET (Datenblatt Fig. 3) | Mit USB läuft die Last aus USB. LED-Lastsprünge stören die −ΔV-Erkennung nicht |
| 3,3 V | **TPS63001** Buck-Boost | Muss 2,0 V (Akku leer) **und** 4,6 V (USB) können. Ein reiner Boost würde bei USB > 3,3 V durchreichen |
| Zusatzschutz | Firmware über `~SHDN` | Bricht ab bei > 140 % der fehlenden Ladung + 10 %, falls −ΔV bei C/5 nicht greift |

## Warnungen

- **Wärme:** Beim Laden entstehen ca. 0,65 W im PNP. Er braucht viel Kupferfläche (Kollektor-Tab, Innenlagen).
  Im geschlossenen Gehäuse wird es warm. Der NTC am Akku ist deshalb Pflicht, nicht optional.
- **Keine Alkali-Batterien laden!** Die Schaltung kann sie nicht erkennen. Ein Aufkleber gehört aufs Gehäuse.
- **Platz:** Die Courtyards aller Bauteile belegen ca. **78 %** beider Seiten (590 von 750 mm²). Üblich
  sind 60–70 %. Das ist nur mit 4 Lagen, 0402 und sehr dichtem Layout machbar. Ob es wirklich passt,
  zeigt erst die Platzierung.
- **ESP32-C6-MINI-1U:** Footprint `lichterkette:ESP32-C6-MINI-1U` ist aus dem KiCad-MINI-1 abgeleitet
  (gleiche Pads, Körper 13,2 × 12,5 mm, ohne Antennen-Sperrflächen; `tools/make_fp_1u.py`).
  Vor der Bestellung mit dem Espressif-Datenblatt gegenprüfen.
- **R16 (LED-Vorwiderstand):** erst nach Messung der Kette festlegen: `R = (3,3 V − Vf) / I_soll`.
- **R6 (R_HOT)** direkt am VCC-Pin des LTC4060 anschließen (Kelvin), so verlangt es das Datenblatt.

## Pinbelegung ESP32-C6

| GPIO | Netz | Funktion |
|---|---|---|
| IO0 | VBAT_SENSE | Akkuspannung (ADC) |
| IO1 | ACP_N | USB vorhanden (aktiv low, weckt aus Deep-Sleep) |
| IO2 | CHRG_N | lädt (aktiv low) |
| IO3 | BTN | Taster |
| IO4 | CHG_DIS | Laden abbrechen |
| IO8 | – | Strapping, 10k Pull-up |
| IO9 | BOOT | Strapping, Testpad |
| IO21/22/23 | DRV_IN1/IN2/NSLEEP | LED-Treiber |

## Noch offen

- [ ] Positionen von Taster, Kabelausgang, USB-C-Öffnung
- [ ] Bauhöhe über/unter der Platine
- [ ] Polungstest der Kette und Strom bei 3,3 V → R16
- [ ] Kapazität der NiMH-Zellen (→ `CONFIG_LK_BAT_CAPACITY_MAH`, ggf. Timer-Kondensator C2)
