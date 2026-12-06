# Bestellung bei JLCPCB (PCB + Bestückung)

Erzeugt mit `python hardware/tools/export_jlc.py` (nach jeder Layout-Änderung neu ausführen).

| Platine | Ordner | Status |
|---|---|---|
| Lichterkette | [`main/`](main) | ✅ vollständig geroutet (4 Lagen), ERC/DRC/Schaltplan-Parität ohne Fehler |
| Programmierboard | [`programmer/`](programmer) | ✅ fertig geroutet, DRC + Schaltplan-Parität ohne Fehler |

## Ablauf auf jlcpcb.com

1. **Add gerber file** → `<name>_gerber.zip`
   - Lichterkette: Layers **4**, PCB Thickness 1.6 mm (oder 1.0 mm, falls das Gehäuse knapp ist),
     Surface Finish ENIG empfohlen (0,5-mm-DFN, 0201)
   - **Panel by JLCPCB** wählen (Platine 25 × 15 mm ist zu klein für die Bestückung als Einzelstück),
     z. B. 3 × 2 mit Randstreifen
   - Programmierboard: Layers 2
2. **PCB Assembly** aktivieren
   - Lichterkette: **Standard PCBA**, **Both Sides** (0201 + beidseitig geht nur bei Standard)
   - Programmierboard: Economic PCBA, Top Side
3. **BOM** → `<name>_bom.csv`, **CPL** → `<name>_cpl.csv`
4. Teile prüfen (alle Positionen haben eine feste LCSC-Nummer, der Abgleich muss nichts raten):
   - 0201-Teile sind Extended Parts (je ca. 3 $ Rüstgebühr), aber alle bei LCSC lieferbar
   - **U2 LTC4060** (C687196): bei LCSC oft 0 Stück → „Global Sourcing“ oder als Kundenteil beistellen
   - **J1 USB4135** (C5438410): bei JLCPCB „nicht verfügbar“ → wie U2 über **Global Sourcing**
     (z. B. DigiKey/Mouser) oder beistellen
   - **L1** (C909806): geringer Bestand, prüfen
   - **U1** ist die Variante **ESP32-C6-MINI-1U-H4** (N4 nicht bei LCSC); dazu eine U.FL-Antenne separat kaufen
5. **Drehung in der 3D-Vorschau prüfen**: JLCPCB nutzt für manche Gehäuse eine andere Nullage
   (typisch SOT-23, SOT-89, DFN, USB-C). Falsch gedrehte Teile direkt im Bestellformular korrigieren.

## Nicht bestückt
- Lichterkette: Lötpads (Akku, LED-Kette, NTC), Pogo-Pads J4; NTC (bedrahtet, am Akku)
- Programmierboard: 6 Pogo-Pins P50 (selbst einlöten), Lötbrücke JP1
