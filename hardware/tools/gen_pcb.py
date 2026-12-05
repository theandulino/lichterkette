"""
Platzierungsstudie: erzeugt hardware/lichterkette.kicad_pcb
- Platine 25 x 15 mm, 4 Lagen
- alle Footprints aus dem Schaltplan, Netze zugeordnet (Ratsnest sichtbar, nichts geroutet)
- Oberseite: ESP32-C6-MINI-1U, USB-C (rechter Rand), Taster, ESP-Beschaltung
- Unterseite: Rest, automatisch dicht gepackt (Courtyard an Courtyard + GAP)

Aufruf mit dem Python von KiCad:
    & "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" hardware/tools/gen_pcb.py [GAP_mm]
"""
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
HW = os.path.normpath(os.path.join(HERE, ".."))
SCH = os.path.join(HW, "lichterkette.kicad_sch")
PCB = os.path.join(HW, "lichterkette.kicad_pcb")
KICAD_CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
FP_ROOT = r"C:/Program Files/KiCad/10.0/share/kicad/footprints"
LOCAL_LIBS = {"lichterkette": os.path.join(HW, "lichterkette.pretty")}

W, H = 25.0, 15.0          # Platinengröße
OX, OY = 100.0, 100.0      # Lage im KiCad-Blatt
EDGE = 0.2                 # Courtyard -> Platinenrand
GAP = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0  # Abstand zwischen Courtyards

TOP_FIXED = ["U1", "J1"]
TOP_PACK = ["SW2", "C10", "C11", "R11", "C12", "R12", "R13", "R14"]


def mm(v):
    return pcbnew.FromMM(v)


def load_netlist():
    tmp = os.path.join(tempfile.gettempdir(), "lk_pcb_net.xml")
    subprocess.run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", tmp, SCH],
                   check=True, capture_output=True)
    root = ET.parse(tmp).getroot()
    comps = {}
    for c in root.find("components"):
        fp = c.findtext("footprint") or ""
        if not fp:
            continue
        sp = c.find("sheetpath").get("tstamps")
        comps[c.get("ref")] = {"value": c.findtext("value"), "fp": fp, "path": sp + c.findtext("tstamps")}
    nets = {}
    for n in root.find("nets"):
        for node in n.iter("node"):
            nets[(node.get("ref"), node.get("pin"))] = n.get("name").lstrip("/")
    return comps, nets


def load_fp(fpid):
    lib, name = fpid.split(":", 1)
    path = LOCAL_LIBS.get(lib, os.path.join(FP_ROOT, lib + ".pretty"))
    fp = pcbnew.FootprintLoad(path, name)
    if fp is None:
        raise RuntimeError("Footprint nicht gefunden: " + fpid)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def flip(fp):
    try:
        fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    except (AttributeError, TypeError):
        fp.Flip(fp.GetPosition(), True)


def cy_bbox(fp):
    """Courtyard-Rechteck (x, y, w, h) in mm, Blattkoordinaten."""
    fp.BuildCourtyardCaches()
    layer = pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd
    poly = fp.GetCourtyard(layer)
    bb = poly.BBox() if poly.OutlineCount() else fp.GetBoundingBox(False, False)
    return (pcbnew.ToMM(bb.GetX()), pcbnew.ToMM(bb.GetY()),
            pcbnew.ToMM(bb.GetWidth()), pcbnew.ToMM(bb.GetHeight()))


def orient(fp, rot, bottom):
    """Setzt Drehung/Seite neu (Footprint muss frisch geladen sein)."""
    fp.SetPosition(pcbnew.VECTOR2I(mm(OX), mm(OY)))
    fp.SetOrientationDegrees(rot)
    if bottom:
        flip(fp)


def move_bbox_to(fp, x, y):
    """Verschiebt so, dass die Courtyard-Ecke oben links bei (x, y) in Platinenkoordinaten liegt."""
    bx, by, _, _ = cy_bbox(fp)
    fp.Move(pcbnew.VECTOR2I(mm(OX + x - bx), mm(OY + y - by)))


class Side:
    def __init__(self, name):
        self.name = name
        self.rects = []

    def free(self, x, y, w, h):
        if x < EDGE - 1e-6 or y < EDGE - 1e-6 or x + w > W - EDGE + 1e-6 or y + h > H - EDGE + 1e-6:
            return False
        for (rx, ry, rw, rh) in self.rects:
            if x < rx + rw + GAP - 1e-6 and rx < x + w + GAP - 1e-6 and \
               y < ry + rh + GAP - 1e-6 and ry < y + h + GAP - 1e-6:
                return False
        return True

    def spot(self, w, h):
        xs = sorted({EDGE} | {rx + rw + GAP for rx, ry, rw, rh in self.rects} | {W - EDGE - w})
        ys = sorted({EDGE} | {ry + rh + GAP for rx, ry, rw, rh in self.rects} | {H - EDGE - h})
        best = None
        for y in ys:
            for x in xs:
                if self.free(x, y, w, h):
                    cand = (y + x * 0.3, x, y)
                    if best is None or cand < best:
                        best = cand
        return None if best is None else (best[1], best[2])

    def add(self, x, y, w, h):
        self.rects.append((x, y, w, h))

    def area(self):
        return sum(w * h for _, _, w, h in self.rects)


def main():
    comps, nets = load_netlist()
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(4)
    ds = board.GetDesignSettings()
    ds.m_CopperEdgeClearance = mm(0.3)
    # Regeln passend zu JLCPCB 4 Lagen (min. 0,09 mm Leiter/Abstand) mit Reserve
    nc = ds.m_NetSettings.GetDefaultNetclass()
    nc.SetClearance(mm(0.15))
    nc.SetTrackWidth(mm(0.15))
    nc.SetViaDiameter(mm(0.45))
    nc.SetViaDrill(mm(0.2))
    ds.m_MinClearance = mm(0.1)
    ds.m_TrackMinWidth = mm(0.1)
    ds.m_MinThroughDrill = mm(0.2)
    ds.m_ViasMinSize = mm(0.4)

    # Umriss
    outline = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_RECT)
    outline.SetStart(pcbnew.VECTOR2I(mm(OX), mm(OY)))
    outline.SetEnd(pcbnew.VECTOR2I(mm(OX + W), mm(OY + H)))
    outline.SetLayer(pcbnew.Edge_Cuts)
    outline.SetWidth(mm(0.05))
    board.Add(outline)

    # Netze
    netobj = {}
    for name in sorted(set(nets.values())):
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        netobj[name] = ni

    top, bot = Side("oben"), Side("unten")
    placed, failed = {}, []

    def new_fp(ref):
        c = comps[ref]
        fp = load_fp(c["fp"])
        fp.SetReference(ref)
        fp.SetValue(c["value"])
        fp.SetPath(pcbnew.KIID_PATH(c["path"]))
        fp.SetParent(board)  # Flip() braucht die Platine (sonst Absturz in pcbnew)
        return fp

    # --- feste Teile oben ---
    u1 = new_fp("U1")
    orient(u1, 0, False)
    _, _, w, h = cy_bbox(u1)
    move_bbox_to(u1, EDGE, (H - h) / 2)
    top.add(EDGE, (H - h) / 2, w, h)
    placed["U1"] = u1

    # USB-C: Drehung so wählen, dass die Buchse nach rechts (+x) zeigt (Pads links im Courtyard)
    best = None
    for rot in (0, 90, 180, 270):
        fp = new_fp("J1")
        orient(fp, rot, False)
        bx, by, bw, bh = cy_bbox(fp)
        px = sum(pcbnew.ToMM(p.GetPosition().x) for p in fp.Pads()) / len(fp.Pads())
        score = (px - bx) / bw  # 0 = Pads ganz links
        if best is None or score < best[0]:
            best = (score, rot)
    j1 = new_fp("J1")
    orient(j1, best[1], False)
    _, _, w, h = cy_bbox(j1)
    move_bbox_to(j1, W - w, (H - h) / 2)  # bündig mit dem rechten Rand
    top.add(W - w, (H - h) / 2, w, h)
    placed["J1"] = j1

    # --- gepackte Teile ---
    def pack(ref, side, other):
        tried = []
        for s in (side, other):
            for rot in (0, 90):
                fp = new_fp(ref)
                orient(fp, rot, s is bot)
                _, _, w, h = cy_bbox(fp)
                pos = s.spot(w, h)
                if pos:
                    tried.append((pos[1] + pos[0] * 0.3 + (0 if s is side else 1000), s, rot, pos, w, h))
            if tried:
                break
        if not tried:
            failed.append(ref)
            return
        _, s, rot, (x, y), w, h = min(tried, key=lambda t: t[0])
        fp = new_fp(ref)
        orient(fp, rot, s is bot)
        move_bbox_to(fp, x, y)
        s.add(x, y, w, h)
        placed[ref] = fp

    def area_of(ref):
        fp = new_fp(ref)
        orient(fp, 0, False)
        _, _, w, h = cy_bbox(fp)
        return w * h

    for ref in sorted(TOP_PACK, key=area_of, reverse=True):
        pack(ref, top, bot)
    rest = [r for r in comps if r not in placed and r not in TOP_PACK]
    for ref in sorted(rest, key=area_of, reverse=True):
        pack(ref, bot, top)

    # Netze an Pads; Bestückungsdruck-Bezeichner ausblenden (zu dicht, bleiben auf Fab-Lage sichtbar)
    for ref, fp in placed.items():
        fp.Reference().SetVisible(False)
        board.Add(fp)
        for pad in fp.Pads():
            n = nets.get((ref, pad.GetNumber()))
            if n:
                pad.SetNet(netobj[n])

    pcbnew.SaveBoard(PCB, board)  # schreibt auch lichterkette.kicad_pro (Regeln)

    total = W * H
    print("Platine %.0f x %.0f mm, Abstand zwischen Courtyards %.2f mm" % (W, H, GAP))
    print("oben : %3d Teile, %5.1f mm2 = %3.0f %%" % (len(top.rects), top.area(), top.area() / total * 100))
    print("unten: %3d Teile, %5.1f mm2 = %3.0f %%" % (len(bot.rects), bot.area(), bot.area() / total * 100))
    print("KEIN PLATZ für:", ", ".join(failed) if failed else "-")
    print("oben :", ", ".join(sorted(r for r, f in placed.items() if not f.IsFlipped())))
    print("unten:", ", ".join(sorted(r for r, f in placed.items() if f.IsFlipped())))

    # DRC
    rpt = os.path.join(tempfile.gettempdir(), "lk_drc.json")
    subprocess.run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "-o", rpt, PCB],
                   capture_output=True)
    try:
        d = json.load(open(rpt, encoding="utf-8"))
        counts = {}
        for v in d.get("violations", []):
            counts[v["type"]] = counts.get(v["type"], 0) + 1
        print("DRC:", counts, "| nicht verbunden (erwartet, ungeroutet):", len(d.get("unconnected_items", [])))
    except Exception as e:  # noqa: BLE001
        print("DRC-Bericht nicht lesbar:", e)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
