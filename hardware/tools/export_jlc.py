"""
Fertigungsdaten für JLCPCB (PCB + Bestückung) erzeugen.

    python hardware/tools/export_jlc.py main
    python hardware/tools/export_jlc.py programmer

Ergebnis in hardware/production/<name>/:
    <name>_gerber.zip   Gerber + Bohrdaten  -> bei "Add gerber file" hochladen
    <name>_bom.csv      Comment, Designator, Footprint, LCSC Part #
    <name>_cpl.csv      Designator, Mid X, Mid Y, Layer, Rotation

Nicht bestückt (nicht in BOM/CPL): Testpunkte/Lötpads, Pogo-Pads, Lötbrücken, Pogo-Pins
(werden von Hand gelötet), Teile ohne Footprint auf der Platine (NTC am Akku).
"""
import csv
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
HW = os.path.normpath(os.path.join(HERE, ".."))
KICAD_CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"

BOARDS = {
    "main": (os.path.join(HW, "lichterkette.kicad_pcb"), os.path.join(HW, "lichterkette.kicad_sch"),
             "F.Cu,In1.Cu,In2.Cu,B.Cu"),
    "programmer": (os.path.join(HW, "programmer", "programmer.kicad_pcb"),
                   os.path.join(HW, "programmer", "programmer.kicad_sch"), "F.Cu,B.Cu"),
}
LAYERS = "F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"
SKIP_FP = ("TestPoint", "Prog_Pogo", "Pogo_Pins", "SolderJumper")


def ascii_only(text):
    """JLCPCB liest die CSV nicht als UTF-8 (aus "grün" wird "gr眉n") -> nur ASCII schreiben."""
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"),
                 ("ß", "ss"), ("Ω", "R"), ("µ", "u"), ("°", "deg")):
        text = text.replace(a, b)
    return text.encode("ascii", "replace").decode("ascii")


def run(args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(" ".join(args) + "\n" + r.stdout + r.stderr)


def main(name):
    pcb, sch, copper = BOARDS[name]
    out = os.path.join(HW, "production", name)
    if os.path.isdir(out):
        shutil.rmtree(out)
    gdir = os.path.join(out, "gerber")
    os.makedirs(gdir)

    # Gerber + Bohrdaten
    run([KICAD_CLI, "pcb", "export", "gerbers", "--layers", copper + "," + LAYERS,
         "--subtract-soldermask", "-o", gdir + os.sep, pcb])
    run([KICAD_CLI, "pcb", "export", "drill", "--format", "excellon", "--excellon-units", "mm",
         "--generate-map", "--map-format", "gerberx2", "-o", gdir + os.sep, pcb])
    zpath = os.path.join(out, name + "_gerber.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(gdir)):
            z.write(os.path.join(gdir, f), f)

    # Bauteile aus dem Schaltplan (Wert, Footprint, LCSC, in_bom)
    tmp = os.path.join(tempfile.gettempdir(), "lk_jlc_net.xml")
    run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", tmp, sch])
    comps = {}
    for c in ET.parse(tmp).getroot().find("components"):
        fp = c.findtext("footprint") or ""
        props = {p.get("name"): p.get("value") for p in c.iter("property")}
        fields = {f.get("name"): (f.text or "") for f in c.iter("field")}
        if not fp or "exclude_from_bom" in props or "exclude_from_board" in props:
            continue
        if any(k in fp for k in SKIP_FP):
            continue
        comps[c.get("ref")] = {"value": c.findtext("value"), "fp": fp.split(":", 1)[1],
                               "lcsc": fields.get("LCSC", "")}

    # BOM (gruppiert)
    groups = {}
    for ref, c in comps.items():
        groups.setdefault((c["value"], c["fp"], c["lcsc"]), []).append(ref)

    def refkey(r):
        p = r.rstrip("0123456789")
        return (p, int(r[len(p):] or 0))

    with open(os.path.join(out, name + "_bom.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (value, fp, lcsc), refs in sorted(groups.items(), key=lambda g: refkey(sorted(g[1], key=refkey)[0])):
            w.writerow([ascii_only(value), ",".join(sorted(refs, key=refkey)), fp, lcsc])

    # CPL aus der Platine
    pos = os.path.join(tempfile.gettempdir(), "lk_jlc_pos.csv")
    run([KICAD_CLI, "pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both",
         "--exclude-dnp", "-o", pos, pcb])
    n = 0
    with open(pos, encoding="utf-8") as fi, \
            open(os.path.join(out, name + "_cpl.csv"), "w", newline="", encoding="utf-8") as fo:
        w = csv.writer(fo)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for row in csv.DictReader(fi):
            if row["Ref"] not in comps:
                continue
            w.writerow([row["Ref"], row["PosX"] + "mm", row["PosY"] + "mm",
                        "Top" if row["Side"].lower() == "top" else "Bottom", row["Rot"]])
            n += 1

    missing = sorted(set(comps) - {r for refs in groups.values() for r in refs})
    print("%s: %d Bauteile in BOM, %d in CPL, %d Positionen ohne LCSC-Nummer (JLCPCB ordnet zu)"
          % (name, len(comps), n, sum(len(r) for k, r in groups.items() if not k[2])))
    if missing:
        print("  Achtung, fehlen:", missing)
    print("  ->", os.path.relpath(out, HW))


if __name__ == "__main__":
    for nm in (sys.argv[1:] or ["main", "programmer"]):
        main(nm)
