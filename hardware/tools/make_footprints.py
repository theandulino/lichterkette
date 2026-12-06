"""
Erzeugt die Projekt-Footprints in hardware/lichterkette.pretty:

1. ESP32-C6-MINI-1U.kicad_mod aus dem KiCad-Footprint
ESP32-C6-MINI-1: gleiche Pads (laut Espressif-Datenblatt identisch), aber
- Modul 13,2 x 12,5 mm statt 13,2 x 16,6 mm (keine PCB-Antenne, U.FL am Modul)
- keine Antennen-Sperrflächen
2. Prog_Pogo_2x3_P1.27mm.kicad_mod: 6 Pogo-Pads (Ø 0,8 mm, Raster 1,27 mm) zum Flashen
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from kisch import _block_end  # noqa: E402

SRC = r"C:/Program Files/KiCad/10.0/share/kicad/footprints/RF_Module.pretty/ESP32-C6-MINI-1.kicad_mod"
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lichterkette.pretty")

# MINI-1: Körper y -11 .. 5,6. MINI-1U ist 4,1 mm kürzer (Antennenteil fällt weg) -> y -6,9 .. 5,6
TOP = 5.6 - 12.5


def strip(s, head, pred):
    """Entfernt alle Blöcke '(head ...' für die pred(block) wahr ist."""
    out, i = [], 0
    while True:
        j = s.find("(" + head, i)
        if j == -1:
            out.append(s[i:])
            return "".join(out)
        k = _block_end(s, j)
        blk = s[j : k + 1]
        out.append(s[i:j])
        if not pred(blk):
            out.append(blk)
        i = k + 1


def rect(layer, x1, y1, x2, y2, w):
    return ('\t(fp_rect (start %.3f %.3f) (end %.3f %.3f) (stroke (width %.2f) (type solid)) '
            '(fill no) (layer "%s") (uuid "00000000-0000-0000-0000-%012d"))\n'
            % (x1, y1, x2, y2, w, layer, abs(hash(layer)) % 10**12))


def main():
    s = open(SRC, encoding="utf-8").read()
    s = s.replace('(footprint "ESP32-C6-MINI-1"', '(footprint "ESP32-C6-MINI-1U"', 1)
    s = s.replace('"ESP32-C6-MINI-1"', '"ESP32-C6-MINI-1U"')
    s = strip(s, "zone", lambda b: True)
    s = strip(s, "model", lambda b: True)
    for head in ("fp_line", "fp_poly", "fp_rect", "fp_arc", "fp_circle"):
        s = strip(s, head, lambda b: re.search(r'\(layer "(F\.CrtYd|F\.Fab|F\.SilkS|Cmts\.User|Dwgs\.User)"\)', b))
    s = strip(s, "fp_text", lambda b: "Antenna" in b or "antenna" in b or "KEEP" in b.upper())
    add = (rect("F.Fab", -6.6, TOP, 6.6, 5.6, 0.1)
           + rect("F.SilkS", -6.75, TOP - 0.15, 6.75, 5.75, 0.12)
           + rect("F.CrtYd", -6.85, TOP - 0.25, 6.85, 5.85, 0.05))
    k = s.rstrip().rfind(")")
    s = s[:k] + add + ")\n"
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "ESP32-C6-MINI-1U.kicad_mod")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)
    print("geschrieben:", os.path.normpath(path))


def pogo_footprint(name, descr, tht=False, mirror=False):
    """
    2 x 3 Pads im 1,27-mm-Raster, Nummerierung wie Conn_02x03_Odd_Even (1 3 5 oben, 2 4 6 unten).
    tht=True: Löcher für Pogo-Pins (Programmierboard). mirror=True: spiegelt in x, damit das
    Programmierboard (Pins nach oben) auf die Pads an der Unterseite der Lichterketten-Platine passt.
    """
    pads = []
    for i in range(3):
        x = (i - 1) * 1.27 * (-1 if mirror else 1)
        for row, num in ((-0.635, 2 * i + 1), (0.635, 2 * i + 2)):
            if tht:
                pads.append('\t(pad "%d" thru_hole circle (at %.3f %.3f) (size 1.05 1.05) (drill 0.7) '
                            '(layers "*.Cu" "*.Mask"))\n' % (num, x, row))
            else:
                pads.append('\t(pad "%d" smd circle (at %.3f %.3f) (size 0.8 0.8) '
                            '(layers "F.Cu" "F.Mask"))\n' % (num, x, row))
    s = ('(footprint "%s"\n\t(version 20241229)\n\t(generator "lk_make_footprints")\n\t(layer "F.Cu")\n'
         '\t(descr "%s")\n\t(attr %s)\n' % (name, descr, "through_hole" if tht else "smd exclude_from_pos_files exclude_from_bom")
         + '\t(property "Reference" "REF**" (at 0 -1.9 0) (layer "F.SilkS") '
           '(effects (font (size 0.8 0.8) (thickness 0.12))))\n'
         + '\t(property "Value" "Prog" (at 0 1.9 0) (layer "F.Fab") '
           '(effects (font (size 0.8 0.8) (thickness 0.12))))\n'
         + rect("F.Fab", -1.8, -1.15, 1.8, 1.15, 0.1)
         + rect("F.CrtYd", -2.05, -1.45, 2.05, 1.45, 0.05)
         + "".join(pads) + ")\n")
    path = os.path.join(OUT_DIR, name + ".kicad_mod")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)
    print("geschrieben:", os.path.normpath(path))


def prog_pads():
    pogo_footprint("Prog_Pogo_2x3_P1.27mm", "6 Pogo-Pads 2x3, Raster 1,27 mm, ohne Loecher")
    pogo_footprint("Pogo_Pins_2x3_P1.27mm_Mirrored",
                   "6 Pogo-Pins P50 2x3, Raster 1,27 mm, gespiegelt (Gegenstueck zu Prog_Pogo_2x3_P1.27mm)",
                   tht=True, mirror=True)


if __name__ == "__main__":
    main()
    prog_pads()
