"""
Programmierboard für die Lichterkette: USB-C -> CH340C (3,3 V) -> Pogo-Pins (2x3, 1,27 mm).
Auto-Reset wie bei den ESP-DevKits (DTR/RTS -> EN/BOOT über zwei NPN).

    python hardware/programmer/gen_programmer.py              -> programmer.kicad_sch
    & "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" hardware/programmer/gen_programmer_pcb.py

Pogo-Belegung (wie J4 auf der Lichterkette):
    1 +3V3 (nur über Lötbrücke JP1)   2 GND   3 TXD0 der Kette   4 RXD0 der Kette   5 EN   6 BOOT (IO9)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
from kisch import Schematic  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "programmer.kicad_sch")

R0402 = "Resistor_SMD:R_0402_1005Metric"
C0402 = "Capacitor_SMD:C_0402_1005Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"


def g(n):
    return round(n * 2.54, 4)


sch = Schematic("programmer", "Lichterkette Programmierboard (USB-UART + Pogo)", rev="0.1", date="2026-12-06")


sch.lcsc = {
    "J1": "C165948",   # HRO TYPE-C-31-M-12
    "U1": "C84681",    # CH340C
    "U2": "C51118",    # AP2112K-3.3TRG1
    "Q1": "C20526",    # MMBT3904
    "Q2": "C20526",
    # Passive fest zuordnen (sonst wählt der JLCPCB-Abgleich 01005 statt 0402)
    "C1": "C19702",                    # 10u 0603 10V X5R
    "C2": "C52923", "C3": "C52923",    # 1u 0402 25V X5R (CL05A105KA5NQNC)
    "C4": "C1525",                     # 100n 0402 16V X7R (CL05B104KO5NNNC)
    "R1": "C25905", "R2": "C25905",    # 5.1k 0402 1%
    "R3": "C25744", "R4": "C25744",    # 10k 0402 1%
    "R5": "C11702",                    # 1k 0402 1%
    "R6": "C25117", "R7": "C25117",    # 470R 0402 1%
    "R8": "C17168",                    # 0R 0402
    "D1": "C12624",                    # LED grün 0603 (Hubei KENTO KT-0603G, JLCPCB-Lager)
}


def R(ref, val, x, y, a, b, fp=R0402):
    sch.part(ref, "Device:R", val, x, y, {"1": a, "2": b}, footprint=fp)


def C(ref, val, x, y, a, b, fp=C0402):
    sch.part(ref, "Device:C", val, x, y, {"1": a, "2": b}, footprint=fp)


def PWR(ref, net, x, y):
    sch.part(ref, "power:PWR_FLAG", "PWR_FLAG", x, y, {"1": net})


# --- USB-C mit Daten
sch.text("USB-C (Daten + 5 V)", g(6), g(6))
usb = {p: "GND" for p in ("A1", "A12", "B1", "B12", "SH")}
usb.update({p: "VBUS" for p in ("A4", "A9", "B4", "B9")})
usb.update({"A5": "CC1", "B5": "CC2", "A6": "USB_DP", "B6": "USB_DP",
            "A7": "USB_DN", "B7": "USB_DN", "A8": None, "B8": None})
sch.part("J1", "Connector:USB_C_Receptacle_USB2.0_16P", "USB-C", g(14), g(20), usb,
         footprint="Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", mpn="HRO TYPE-C-31-M-12")
R("R1", "5.1k", g(30), g(14), "CC1", "GND")
R("R2", "5.1k", g(36), g(14), "CC2", "GND")
C("C1", "10u", g(42), g(14), "VBUS", "GND", fp=C0603)
PWR("#FLG01", "VBUS", g(48), g(10))
PWR("#FLG02", "GND", g(48), g(18))

# --- 3,3 V
sch.text("3,3 V (AP2112K)", g(6), g(40))
sch.part("U2", "Regulator_Linear:AP2112K-3.3", "AP2112K-3.3", g(20), g(50),
         {"1": "VBUS", "2": "GND", "3": "VBUS", "4": None, "5": "+3V3"}, mpn="Diodes AP2112K-3.3TRG1")
C("C2", "1u", g(8), g(52), "VBUS", "GND")
C("C3", "1u", g(32), g(52), "+3V3", "GND")
R("R5", "1k", g(38), g(48), "+3V3", "LED_A")
sch.part("D1", "Device:LED", "LED green", g(44), g(52), {"1": "GND", "2": "LED_A"},
         footprint="LED_SMD:LED_0603_1608Metric")

# --- USB-UART
sch.text("USB-UART CH340C (VCC = V3 = 3,3 V -> 3,3-V-Pegel)", g(60), g(6))
sch.part("U1", "Interface_USB:CH340C", "CH340C", g(76), g(26), {
    "1": "GND", "2": "U_TXD", "3": "U_RXD", "4": "CH_V3", "5": "USB_DP", "6": "USB_DN",
    "7": None, "8": None, "9": None, "10": None, "11": None, "12": None,
    "13": "DTR", "14": "RTS", "15": None, "16": "+3V3"}, mpn="WCH CH340C")
C("C4", "100n", g(92), g(14), "+3V3", "GND")
# Datenblatt: bei VCC = 3,3 V wird V3 mit VCC verbunden (0 Ohm, damit die ERC zwei Power-Ausgänge akzeptiert)
R("R8", "0R", g(86), g(40), "CH_V3", "+3V3")
R("R6", "470R", g(96), g(26), "U_TXD", "T_RX")   # zur RXD0 der Kette
R("R7", "470R", g(102), g(26), "T_TX", "U_RXD")  # von TXD0 der Kette

# --- Auto-Reset (wie ESP32-DevKitC)
sch.text("Auto-Reset: DTR/RTS -> EN / BOOT", g(60), g(46))
R("R3", "10k", g(64), g(56), "DTR", "Q1_B")
sch.part("Q1", "Transistor_BJT:MMBT3904", "MMBT3904", g(72), g(56), {"1": "Q1_B", "2": "RTS", "3": "T_EN"})
R("R4", "10k", g(64), g(70), "RTS", "Q2_B")
sch.part("Q2", "Transistor_BJT:MMBT3904", "MMBT3904", g(72), g(70), {"1": "Q2_B", "2": "DTR", "3": "T_BOOT"})

# --- Pogo-Pins
sch.text("Pogo-Pins zur Lichterkette (gespiegelt)", g(100), g(46))
sch.part("J2", "Connector_Generic:Conn_02x03_Odd_Even", "Pogo 2x3", g(108), g(58),
         {"1": "T_3V3", "2": "GND", "3": "T_TX", "4": "T_RX", "5": "T_EN", "6": "T_BOOT"},
         footprint="lichterkette:Pogo_Pins_2x3_P1.27mm_Mirrored", mpn="6x Pogo-Pin P50 (Ø 0,68 mm)")
sch.part("JP1", "Jumper:SolderJumper_2_Open", "3V3 zur Kette", g(100), g(70),
         {"1": "+3V3", "2": "T_3V3"}, footprint="Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm", in_bom=False)

sch.save(OUT)
print("geschrieben:", os.path.normpath(OUT), "-", len(sch.parts), "Bauteile")
