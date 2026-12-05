# Hardware (Stand v0.3, Variante A: LTC4060 schlank, 25 × 15 mm beidseitig)

Die Platine (**max. 25 × 15 mm, beidseitig bestückt**) sitzt im Elektronikfach des originalen
Batteriekastens. Die **2× NiMH-AA-Akkus bleiben im Originalfach**.

- **Schaltplan:** [`lichterkette.kicad_sch`](lichterkette.kicad_sch) (KiCad 10), Vorschau: [`lichterkette.svg`](lichterkette.svg)
- **Erzeugt von:** [`tools/gen_schematic.py`](tools/gen_schematic.py). Änderungen bitte dort machen und neu erzeugen:

```powershell
python hardware/tools/gen_schematic.py
& "C:\Program Files\KiCad\10.0\bin\kicad-cli.exe" sch erc hardware/lichterkette.kicad_sch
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
| Lader | **LTC4060EDHC** (DFN-16) | NiMH-Lader mit −ΔV, Timer, NTC, Statusausgängen; läuft ohne Firmware |
| Ladestrom | **250 mA** (R_PROG 5,62 kΩ) | Datenblatt: brauchbar ab ca. 200 mA. Weniger Strom = weniger Wärme auf 25 × 15 mm |
| Timer | 1 nF → **8,8 h** | `t = 1,567e6 · R_PROG · C`; reicht für 2000 mAh von leer (≈ 2,4 Ah bei 250 mA) |
| Längstransistor | BCX53-16 (SOT-89) | Verlust typ. 0,65 W, max. 0,86 W (`I · (VBUS − VBAT)`). Braucht Kupferfläche am Kollektor |
| Ein/Aus | Soft-Off per Taster | Spart den Schiebeschalter (≈ 50 mm²). Aus = Deep-Sleep, ca. 60 µA → Akku hält Jahre |
| USB-C | GCT USB4135, 6 Pin, reines SMD | Spart ≈ 100 mm² (keine Durchsteckstifte). Nur Laden, keine Datenleitungen |
| Flashen | UART-Pads (Pogo-Pins) | Einmalig, danach per WLAN (OTA) |
| Kabel | SMD-Lötpads 2 × 2 mm | Akku, LED-Kette und NTC werden direkt angelötet |
| NTC | 10 k (B ≈ 3435) + R_HOT 4,42 k | Laden nur zwischen 5 und 45 °C, Abbruch bei 55 °C. **Am Akku befestigen**, weg vom PNP |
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
- **ESP32-C6-MINI-1U:** In KiCad gibt es nur den Footprint der MINI-1 (mit Antenne). Die Pinbelegung ist gleich.
  Den Footprint vor dem Layout gegen den -1U aus der Espressif-KiCad-Bibliothek tauschen.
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
