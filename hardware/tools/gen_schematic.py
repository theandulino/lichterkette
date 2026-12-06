"""
Erzeugt hardware/lichterkette.kicad_sch (KiCad 10).

    python hardware/tools/gen_schematic.py
    kicad-cli sch erc hardware/lichterkette.kicad_sch

Quellen der Beschaltung:
- LTC4060: Datenblatt 4060f (Linear Technology), Abschnitte Applications Information,
  Figure 2 (Full Featured) und Figure 3 (Power Path Control).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from kisch import Schematic  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "lichterkette.kicad_sch")


def g(n):
    """Rasterpunkt (2,54 mm)."""
    return round(n * 2.54, 4)


R0402 = "Resistor_SMD:R_0402_1005Metric"
R0201 = "Resistor_SMD:R_0201_0603Metric"
R0603 = "Resistor_SMD:R_0603_1608Metric"
R0805 = "Resistor_SMD:R_0805_2012Metric"
C0402 = "Capacitor_SMD:C_0402_1005Metric"
C0201 = "Capacitor_SMD:C_0201_0603Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
C1206 = "Capacitor_SMD:C_1206_3216Metric"
TP = "TestPoint:TestPoint_Pad_D1.0mm"
WIRE2 = "Connector_Wire:SolderWire-0.1sqmm_1x02_P3.6mm_D0.4mm_OD1mm"

sch = Schematic("lichterkette", "Lichterkette ESP32-C6 / 2x NiMH AA / LTC4060",
                rev="0.2", date="2026-12-05")


# LCSC-Nummern (JLCPCB-Bestückung). Passive ohne Nummer ordnet der JLCPCB-BOM-Abgleich nach Wert/Bauform zu.
# Stand 2026-12: U2 (LTC4060) bei LCSC 0 Stück -> JLCPCB "Global Sourcing"; J1 und L1 ggf. ebenso.
sch.lcsc = {
    "U1": "C20627095",  # ESP32-C6-MINI-1U-H4 (N4 bei LCSC nicht gelistet; H4 = gleiches Modul bis 105 C)
    "U2": "C687196",    # LTC4060EDHC#TRPBF
    "U3": "C28060",     # TPS63001DRCR
    "U4": "C39159",     # DRV8837DSGR
    "Q1": "C47787",     # Nexperia BCX53-16,115
    "Q2": "C15127",     # AO3401A
    "Q3": "C8545",      # 2N7002
    "D1": "C8598",      # B5819W
    "F1": "C2846895",   # JKSEMI SMD1206-110 (1,1 A hold)
    "L1": "C909806",    # Murata DFE252012F-1R5M=P2
    "J1": "C5438410",   # GCT USB4135-GF-A
    "SW2": "C79167",    # Panasonic EVQ-P7A01P
    # Passive (fest zugeordnet, sonst wählt der JLCPCB-Abgleich 0603 statt 0201)
    "C1": "C15849",     # 1u 0603 50V X5R
    "C2": "C3870067",   # 1n 0201 C0G 50V (Murata GRM0335C1H102JE01D)
    "C3": "C19702", "C5": "C19702", "C10": "C19702", "C13": "C19702",   # 10u 0603 10V X5R
    "C4": "C49062", "C6": "C49062", "C11": "C49062", "C14": "C49062", "C15": "C49062",  # 100n 0201 10V
    "C7": "C45783", "C8": "C45783",   # 22u 0805 25V
    "C12": "C53067",    # 1u 0201 6.3V X5R
    "R1": "C274341", "R2": "C274341",  # 5.1k 0201 1% (YAGEO)
    "R3": "C22936",     # 1R 0603
    "R4": "C270364", "R7": "C270364", "R8": "C270364", "R13": "C270364", "R14": "C270364",
    "R15": "C270364",   # 100k 0201 1%
    "R5": "C166152",    # 5.62k 0201 1% (RALEC RTT015621FTH)
    "R6": "C965362",    # 4.7k 0201 1% (UNI-ROYAL NQ01WMF4701TEE)
    "R9": "C473482", "R10": "C473482",  # 1M 0201 1%
    "R11": "C473048", "R12": "C473048",  # 10k 0201 1%
    "R16": "C17415",    # 10R 0805 (nach Messung der Kette anpassen)
}


def R(ref, val, x, y, a, b, fp=R0201, mpn=""):
    sch.part(ref, "Device:R", val, x, y, {"1": a, "2": b}, footprint=fp, mpn=mpn)


def C(ref, val, x, y, a, b, fp=C0201, mpn=""):
    sch.part(ref, "Device:C", val, x, y, {"1": a, "2": b}, footprint=fp, mpn=mpn)


def PWR(ref, net, x, y):
    sch.part(ref, "power:PWR_FLAG", "PWR_FLAG", x, y, {"1": net})


def TPT(ref, net, x, y):
    sch.part(ref, "Connector:TestPoint", net, x, y, {"1": net}, footprint=TP, in_bom=False)


# ======================================================================== USB-C
sch.text("1  USB-C 5 V nur Laden (6 Pin, reines SMD). Flashen: UART-Testpads, danach OTA", g(6), g(6))
sch.part("J1", "Connector:USB_C_Receptacle_PowerOnly_6P", "USB-C 6P", g(14), g(20),
         {"A5": "CC1", "B5": "CC2", "A9": "VBUS", "B9": "VBUS", "A12": "GND", "B12": "GND", "SH": "GND"},
         footprint="Connector_USB:USB_C_Receptacle_GCT_USB4135-GF-A_6P_TopMnt_Horizontal",
         mpn="GCT USB4135-GF-A")
R("R1", "5.1k", g(30), g(14), "CC1", "GND")
R("R2", "5.1k", g(36), g(14), "CC2", "GND")
# Datenblatt: ~1 Ohm in Reihe mit dem Keramik-Eingangskondensator gegen Einschaltspitzen
R("R3", "1R", g(42), g(12), "VBUS", "VBUS_C", fp=R0603)
C("C1", "1u", g(42), g(20), "VBUS_C", "GND", fp=C0603)
R("R4", "100k", g(48), g(14), "VBUS", "GND")  # zieht VBUS ohne USB sicher auf 0 V (Gate Q2)
PWR("#FLG01", "VBUS", g(54), g(10))
PWR("#FLG02", "GND", g(54), g(18))

# ======================================================================== Lader LTC4060
sch.text("2  NiMH-Lader LTC4060: 2 Zellen, 250 mA, -dV + Timer 8,8 h + NTC", g(6), g(36))
sch.part("U2", "Battery_Management:LTC4060EDHC", "LTC4060EDHC", g(26), g(56), {
    "1": "CHG_DRIVE", "2": "VCELL", "3": "CHG_SENSE", "4": "CHG_TIMER",
    "5": "CHG_SHDN_N", "6": "GND",          # PAUSE: interner Pull-up -> fest auf GND
    "7": "CHG_PROG", "8": "GND",            # ARCT = GND: Auto-Recharge aus
    "9": "VBUS", "10": "GND",               # SEL0 = VCC, SEL1 = GND: 2 Zellen
    "11": "CHG_NTC", "12": "GND",           # CHEM = GND: NiMH
    "13": "ACP_N", "14": "VBUS", "15": "CHRG_N", "16": "GND", "17": "GND",
}, mpn="Analog Devices LTC4060EDHC#PBF")
# PNP-Längstransistor: Emitter an SENSE, Basis an DRIVE, Kollektor an den Akku
sch.part("Q1", "Transistor_BJT:BCX53", "BCX53-16", g(48), g(52),
         {"1": "CHG_DRIVE", "2": "VCELL", "3": "CHG_SENSE"},
         mpn="Nexperia BCX53-16 (SOT-89, bis 0,86 W -> Kupferfläche am Kollektor!)")
R("R5", "5.62k 1%", g(10), g(72), "CHG_PROG", "GND")       # I = 930 * 1,5 V / R = 248 mA
C("C2", "1n C0G", g(42), g(66), "CHG_TIMER", "GND")        # t = 1,567e6 * 5620 * 1n = 8,8 h
R("R6", "4.7k 1%", g(4), g(48), "VBUS", "CHG_NTC")         # R_HOT = R_NTC(45 C): B3435-NTC ~4,85k
# Thermistor sitzt am Akku, verbunden über TP11 (NTC) und TP10 (Akku -)
sch.part("TH1", "Device:Thermistor_NTC", "10k B3435 (am Akku)", g(4), g(60),
         {"1": "CHG_NTC", "2": "GND"}, on_board=False, mpn="Murata NXRT15XH103FA1B040 (bedrahtet)")
C("C3", "10u", g(54), g(64), "VCELL", "GND", fp=C0603)    # C_BAT gegen Kontaktprellen
R("R7", "100k", g(34), g(76), "VBUS", "CHG_SHDN_N")
sch.part("Q3", "Transistor_FET:2N7002", "2N7002", g(44), g(80),
         {"1": "CHG_DIS", "2": "GND", "3": "CHG_SHDN_N"})
R("R8", "100k", g(36), g(86), "CHG_DIS", "GND")            # ohne ESP: Laden aktiv

# ======================================================================== Akku + Power-Path
sch.text("3  Akku 2x NiMH AA + Power-Path (USB versorgt die Last beim Laden). Aus = Soft-Off", g(6), g(96))
PAD = "TestPoint:TestPoint_Pad_1.5x1.5mm"
sch.part("TP9", "Connector:TestPoint", "Akku +", g(10), g(106), {"1": "BAT_RAW"}, footprint=PAD, in_bom=False)
sch.part("TP10", "Connector:TestPoint", "Akku -", g(16), g(106), {"1": "GND"}, footprint=PAD, in_bom=False)
# NTC: ein Bein an TP11, das andere zusammen mit dem Akku-Minus-Draht auf TP10
sch.part("TP11", "Connector:TestPoint", "NTC", g(10), g(124), {"1": "CHG_NTC"},
         footprint="TestPoint:TestPoint_Pad_1.0x1.0mm", in_bom=False)
sch.part("F1", "Device:Polyfuse", "1.1A hold", g(18), g(112), {"1": "BAT_RAW", "2": "VCELL"},
         footprint="Fuse:Fuse_1206_3216Metric", mpn="JKSEMI SMD1206-110")
# P-FET: ohne USB leitend (Gate = VBUS = 0 V), mit USB gesperrt; Body-Diode Akku -> Last
sch.part("Q2", "Transistor_FET:AO3401A", "AO3401A", g(30), g(108),
         {"1": "VBUS", "2": "VSYS", "3": "VCELL"})
sch.part("D1", "Device:D_Schottky", "B5819W", g(30), g(120), {"1": "VSYS", "2": "VBUS"},
         footprint="Diode_SMD:D_SOD-123", mpn="B5819W")
R("R9", "1M", g(54), g(108), "VCELL", "VBAT_SENSE")
R("R10", "1M", g(54), g(118), "VBAT_SENSE", "GND")
C("C4", "100n", g(60), g(118), "VBAT_SENSE", "GND")
PWR("#FLG03", "VSYS", g(50), g(104))

# ======================================================================== Buck-Boost 3,3 V
sch.text("4  Buck-Boost 1,8-5,5 V -> 3,3 V (Akku 2,0-2,9 V oder USB 4,6 V)", g(72), g(6))
C("C5", "10u", g(74), g(20), "VSYS", "GND", fp=C0603)
C("C6", "100n", g(80), g(24), "VSYS", "GND")
sch.part("U3", "Regulator_Switching:TPS63001", "TPS63001", g(98), g(20), {
    "1": "+3V3", "2": "BB_L2", "3": "GND", "4": "BB_L1", "5": "VSYS", "6": "VSYS",
    "7": "GND", "8": "VSYS", "9": "GND", "10": "+3V3", "11": "GND",
}, footprint="Package_SON:Texas_DRC0010J", mpn="TI TPS63001DRCR")  # Wärme-Vias erst im Layout
sch.part("L1", "Device:L", "1.5u", g(84), g(34), {"1": "BB_L1", "2": "BB_L2"},
         footprint="Inductor_SMD:L_1008_2520Metric", mpn="Murata DFE252012F-1R5M (Isat 3,1 A)")
C("C7", "22u", g(112), g(20), "+3V3", "GND", fp=C0805)
C("C8", "22u", g(118), g(20), "+3V3", "GND", fp=C0805)

# ======================================================================== ESP32-C6
sch.text("5  ESP32-C6-MINI-1U (externe Antenne, U.FL am Modul)", g(72), g(44))
esp = {p: "GND" for p in ("1", "2", "11", "14") + tuple(str(n) for n in range(36, 54))}
esp.update({
    "3": "+3V3", "8": "EN",
    "12": "VBAT_SENSE",   # IO0  ADC1_CH0
    "13": "ACP_N",        # IO1  USB da (LTC4060 ~ACP), LP-GPIO -> Deep-Sleep-Wakeup
    "5": "CHRG_N",        # IO2  lädt (LTC4060 ~CHRG)
    "6": "BTN",           # IO3  Taster (LP-GPIO)
    "9": "CHG_DIS",       # IO4  Laden abbrechen (Sicherheitsabschaltung)
    "10": None, "15": None, "16": None,  # IO5-IO7 frei
    "22": "IO8",          # Strapping: Pull-up
    "23": "BOOT",         # IO9  Strapping: Testpad nach GND
    "17": None, "18": None,              # IO12, IO13 (kein USB-Daten an der 6P-Buchse)
    "19": None, "20": None, "24": None, "25": None, "26": None,
    "27": "DRV_IN1", "28": "DRV_IN2", "29": "DRV_NSLEEP",  # IO21-IO23
    "30": "RXD0", "31": "TXD0",
    "4": None, "7": None, "21": None, "32": None, "33": None, "34": None, "35": None,
})
sch.part("U1", "RF_Module:ESP32-C6-MINI-1", "ESP32-C6-MINI-1U-H4", g(92), g(70), esp,
         footprint="lichterkette:ESP32-C6-MINI-1U", mpn="Espressif ESP32-C6-MINI-1U-H4")
C("C10", "10u", g(114), g(56), "+3V3", "GND", fp=C0603)
C("C11", "100n", g(120), g(56), "+3V3", "GND")
R("R11", "10k", g(114), g(70), "+3V3", "EN")
C("C12", "1u", g(120), g(70), "EN", "GND")
R("R12", "10k", g(114), g(84), "+3V3", "IO8")
R("R13", "100k", g(126), g(56), "+3V3", "ACP_N")
R("R14", "100k", g(132), g(56), "+3V3", "CHRG_N")

# ======================================================================== LED-Treiber
sch.text("6  LED-Treiber DRV8837 (einfache + antiparallele Ketten)", g(150), g(6))
sch.part("U4", "Driver_Motor:DRV8837", "DRV8837", g(160), g(22),
         {"1": "+3V3", "2": "OUT1", "3": "LED_B", "4": "GND", "5": "DRV_IN2", "6": "DRV_IN1",
          "7": "DRV_NSLEEP", "8": "+3V3", "9": "GND"}, mpn="TI DRV8837DSGR")
R("R15", "100k", g(148), g(34), "DRV_NSLEEP", "GND")
C("C13", "10u", g(172), g(36), "+3V3", "GND", fp=C0603)
C("C14", "100n", g(178), g(36), "+3V3", "GND")
R("R16", "10R (nach Messung)", g(178), g(20), "OUT1", "LED_A", fp=R0805)
sch.part("TP13", "Connector:TestPoint", "LED A", g(190), g(16), {"1": "LED_A"}, footprint=PAD, in_bom=False)
sch.part("TP14", "Connector:TestPoint", "LED B", g(196), g(16), {"1": "LED_B"}, footprint=PAD, in_bom=False)

# ======================================================================== Taster + Testpunkte
sch.text("7  Seitentaster + Pogo-Pads zum Flashen (UART)", g(150), g(50))
sch.part("SW2", "Switch:SW_Push", "Taster", g(158), g(58), {"1": "BTN", "2": "GND"},
         footprint="Button_Switch_SMD:SW_SPST_EVQP7A", mpn="Panasonic EVQ-P7A01P (seitlich, 90°)")
C("C15", "100n", g(168), g(60), "BTN", "GND")
# Pogo-Pads zum Flashen (Gegenstück: Programmierboard, hardware/programmer)
#   1 +3V3   2 GND   3 TXD0   4 RXD0   5 EN   6 BOOT (IO9)
sch.part("J4", "Connector_Generic:Conn_02x03_Odd_Even", "Prog (Pogo)", g(158), g(78),
         {"1": "+3V3", "2": "GND", "3": "TXD0", "4": "RXD0", "5": "EN", "6": "BOOT"},
         footprint="lichterkette:Prog_Pogo_2x3_P1.27mm", in_bom=False)

sch.save(OUT)
print("geschrieben:", os.path.normpath(OUT), "-", len(sch.parts), "Bauteile")
