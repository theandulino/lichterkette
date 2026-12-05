# Hardware-Konzept (Stand v0.1)

Die Platine (25 × 15 mm) sitzt im Elektronikfach des originalen Batteriekastens.
Die **2× NiMH-AA-Akkus bleiben im Originalfach**, inklusive Federkontakten und Schiebeschalter.

## Blockschaltbild

```
USB-C 5V ──► P-FET (Laden an/aus) ──► Konstantstrom ~150 mA ──► Schottky ──┐
   │              ▲ GPIO2 CHG_OFF (high = aus, Pull-down = an)              │
   └─► Teiler 100k/100k ──► GPIO1 VBUS                                      │
   └─► D+/D- ──► ESP32-C6 nativer USB (Flashen, Log)                        │
                                                                            ▼
2× NiMH AA (2,0–2,9 V) ──► Schiebeschalter ──► BAT+ ──┬──► Teiler 1M/1M + 100nF ──► GPIO0 (ADC)
                                                      │
                                                      └──► Boost 3,3 V (TPS61023)
                                                               │
                                          ┌────────────────────┼─────────────────────┐
                                          ▼                    ▼                     ▼
                                   ESP32-C6-MINI-1U      DRV8837 (VM, VCC)       Taster GPIO3
                                   + FPC-Antenne         IN1 GPIO21              (gegen GND)
                                                         IN2 GPIO22
                                                         nSLEEP GPIO23 + 100k Pull-down
                                                         OUT1/OUT2 ─[R]─► LED-Kette
```

## Bauteile (Vorschlag)

| Funktion | Bauteil | Bemerkung |
|---|---|---|
| MCU | ESP32-C6-MINI-1U (13,2 × 12,5 mm) | U.FL plus FPC-Klebeantenne an der Gehäusewand, weg von den Zellen |
| 3,3 V | TPS61023 + 1 µH | Boost ab 0,5 V Eingang, ca. 20 µA Ruhestrom. Ausgang ≥ 2 × 22 µF + 100 µF für WLAN-Spitzen |
| LED-Treiber | DRV8837 (WSON 2 × 2 mm) | Funktioniert für einfache und antiparallele Ketten, im Sleep ca. 15 nA |
| LED-Vorwiderstand | 0805, Wert nach Messung | R = (3,3 V − Vf) / I_soll. Weil die 3,3 V geregelt sind, bleibt die Helligkeit über die ganze Akkuladung konstant |
| Laden | P-FET + Stromquelle 150 mA + Schottky | Ca. 0,4 W Verlust, deshalb Bauteil im SOT-89 oder SOT-223 auf der Unterseite |
| USB-C | 6-Pin oder 16-Pin, Mid-Mount | CC1/CC2 je 5,1 kΩ nach GND |
| Akkumessung | 1 MΩ / 1 MΩ + 100 nF | ca. 1,2 µA Dauerstrom |
| Testpads | GPIO9 (BOOT), EN, GND, 3V3, D+/D- | Notfall-Flashen |

## Laden (NiMH, 2 Zellen in Reihe)

- **Konstantstrom ca. C/13** (150 mA bei 2000 mAh). Ein Dauerladen mit diesem Strom
  verkraften NiMH-Zellen. Lädt die Firmware nicht oder hängt sie, passiert also nichts.
- Die Firmware schaltet das Laden über `CHG_OFF` ab:
  - nach der berechneten Zeit (fehlende Kapazität × 1,4 / Ladestrom, max. 16 h)
  - oder sobald die Spannung unter Ladestrom ≥ 3,0 V (1,5 V/Zelle) ist
- Ohne laufende Firmware ist `CHG_OFF` per Pull-down low. Die Hardware lädt dann
  trotzdem, auch wenn die Zellen zu leer für den Boost-Wandler sind.
- **Keine Alkali-Batterien laden!** Die Schaltung kann sie nicht von Akkus unterscheiden.
  Ein Aufkleber „nur NiMH-Akkus“ aufs Gehäuse.
- Balancing ist bei NiMH in Reihe nicht nötig. Die langsame Überladung gleicht die
  Zellen aus.

## Schutz

- **Tiefentladung:** Bei 2,1 V (1,05 V/Zelle) schaltet die Firmware ab und geht in
  Deep-Sleep, bis USB eingesteckt wird. Das schützt die schwächere Zelle vor Umpolung.
- **Verpolung** beim Einlegen (optional): P-FET in der BAT+-Leitung.

## Noch offen

- [ ] Positionen von Taster, Schiebeschalter, Kabelausgang und USB-C-Öffnung (von einer Platinenecke aus)
- [ ] Bauhöhe über und unter der Platine (Gehäuse außen ca. 12,5 mm)
- [ ] Polungstest der Kette (einfach oder antiparallel) und Strom bei 3 V
- [ ] Kapazität der verwendeten NiMH-Zellen (für `CONFIG_LK_BAT_CAPACITY_MAH`)
