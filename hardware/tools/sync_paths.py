"""
Verknüpft die Footprints einer Platine (über die Referenz) neu mit den Symbolen des Schaltplans
und überträgt Wert und LCSC-Nummer. Nötig, wenn der Schaltplan neu erzeugt wurde.

    & "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" hardware/tools/sync_paths.py <board.kicad_pcb> <schematic.kicad_sch>
"""
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pcbnew

KICAD_CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"


def main(pcb_path, sch_path):
    tmp = os.path.join(tempfile.gettempdir(), "lk_sync_net.xml")
    subprocess.run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", tmp, sch_path],
                   check=True, capture_output=True)
    comps = {}
    for c in ET.parse(tmp).getroot().find("components"):
        fields = {f.get("name"): (f.text or "") for f in c.iter("field")}
        fields["Datasheet"] = c.findtext("datasheet") or ""
        fields["_no_bom"] = any(pr.get("name") == "exclude_from_bom" for pr in c.iter("property"))
        comps[c.get("ref")] = (c.find("sheetpath").get("tstamps") + c.findtext("tstamps"),
                               c.findtext("value"), fields)
    board = pcbnew.LoadBoard(pcb_path)
    n = 0
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref not in comps:
            print("nicht im Schaltplan:", ref)
            continue
        path, value, fields = comps[ref]
        fp.SetPath(pcbnew.KIID_PATH(path))
        fp.SetValue(value)
        if fields.pop("_no_bom", False):
            fp.SetExcludedFromBOM(True)
            fp.SetExcludedFromPosFiles(True)
        for name, text in fields.items():
            if name in ("Reference", "Value", "Footprint", "Description"):
                continue
            if not text and name != "Datasheet":
                continue
            fp.SetField(name, text)
        # Zusatzfelder (LCSC, MPN, Datasheet ...) nie auf den Bestückungsdruck
        for fld in fp.GetFields():
            if not (fld.IsReference() or fld.IsValue()):
                fld.SetVisible(False)
        n += 1
    pcbnew.SaveBoard(pcb_path, board)
    print("%d Footprints mit dem Schaltplan verknüpft: %s" % (n, os.path.basename(pcb_path)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
