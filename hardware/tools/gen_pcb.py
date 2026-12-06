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
# Kleinteile, die direkt an bestimmte IC-Pins gehören (kurze Wege, sonst nicht routbar)
ATTACH = {
    "L1": ("U3", ["2", "4"]),   # Spule an L1/L2 des TPS63001
    "C2": ("U2", ["4"]),        # Timer-Kondensator an TIMER des LTC4060
    "R5": ("U2", ["7"]),        # PROG-Widerstand
    "R6": ("U2", ["11"]),       # NTC-Vorwiderstand
}
OX, OY = 100.0, 100.0      # Lage im KiCad-Blatt
EDGE = 0.2                 # Courtyard -> Platinenrand
GAP = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0  # Abstand zwischen Courtyards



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

    def spot(self, w, h, zone=None, score=None):
        """Bester freier Platz (oben-links bevorzugt), optional nur innerhalb zone=(x0,y0,x1,y1)."""
        x0, y0, x1, y1 = zone if zone else (0, 0, W, H)
        xs = {max(EDGE, x0), x1 - w, W - EDGE - w} | {rx + rw + GAP for rx, ry, rw, rh in self.rects}
        ys = {max(EDGE, y0), y1 - h, H - EDGE - h} | {ry + rh + GAP for rx, ry, rw, rh in self.rects}
        best = None
        for y in sorted(ys):
            for x in sorted(xs):
                if x < x0 - 1e-6 or y < y0 - 1e-6 or x + w > x1 + 1e-6 or y + h > y1 + 1e-6:
                    continue
                if self.free(x, y, w, h):
                    cand = (score(x, y, w, h) if score else y + x * 0.3, x, y)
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

    def facing_rot(ref, bottom, pad_names, direction):
        """Drehung, bei der die Pads pad_names im Courtyard am weitesten in direction liegen."""
        best = None
        for rot in (0, 90, 180, 270):
            fp = new_fp(ref)
            orient(fp, rot, bottom)
            bx, by, bw, bh = cy_bbox(fp)
            if pad_names is None:
                # Ursprung liegt auf der Gegenseite des Stößels (Courtyard ragt zum Stößel hin weiter)
                o = fp.GetPosition()
                px, py = 2 * bx + bw - pcbnew.ToMM(o.x), 2 * by + bh - pcbnew.ToMM(o.y)
            else:
                ps = [p for p in fp.Pads() if p.GetNumber() in pad_names] or list(fp.Pads())
                px = sum(pcbnew.ToMM(p.GetPosition().x) for p in ps) / len(ps)
                py = sum(pcbnew.ToMM(p.GetPosition().y) for p in ps) / len(ps)
            score = {"right": (px - bx) / bw, "left": 1 - (px - bx) / bw,
                     "down": (py - by) / bh, "up": 1 - (py - by) / bh}[direction]
            if best is None or score > best[0]:
                best = (score, rot)
        return best[1]

    def fix(ref, bottom, rot, anchor):
        """anchor(w, h) -> (x, y) der Courtyard-Ecke oben links."""
        fp = new_fp(ref)
        orient(fp, rot, bottom)
        _, _, w, h = cy_bbox(fp)
        x, y = anchor(w, h)
        move_bbox_to(fp, x, y)
        (bot if bottom else top).add(x, y, w, h)
        placed[ref] = fp

    def attach_score(ref):
        """Für Teile in ATTACH: Abstand zur Mitte der Ziel-Pins des schon platzierten ICs."""
        if ref not in ATTACH or ATTACH[ref][0] not in placed:
            return None
        tgt, pins = ATTACH[ref]
        ps = [q for q in placed[tgt].Pads() if q.GetNumber() in pins]
        ax = sum(pcbnew.ToMM(q.GetPosition().x) for q in ps) / len(ps) - OX
        ay = sum(pcbnew.ToMM(q.GetPosition().y) for q in ps) / len(ps) - OY

        def score(x, y, w, h):
            return ((x + w / 2 - ax) ** 2 + (y + h / 2 - ay) ** 2) ** 0.5
        return score

    def pack(ref, side, zone):
        tried = []
        score = attach_score(ref)
        for z in (zone, None):           # erst in der Zone, sonst irgendwo auf der Seite
            for s in ((side,) if z else (side, top if side is bot else bot)):
                for rot in ((0, 90, 180, 270) if score else (0, 90)):
                    fp = new_fp(ref)
                    orient(fp, rot, s is bot)
                    _, _, w, h = cy_bbox(fp)
                    pos = s.spot(w, h, z, score)
                    if pos:
                        val = score(pos[0], pos[1], w, h) if score else pos[1] + pos[0] * 0.3
                        tried.append((0 if s is side else 1, val, s, rot, pos, w, h))
            if tried:
                break
        if not tried:
            failed.append(ref)
            return
        _, _, s, rot, (x, y), w, h = min(tried, key=lambda t: (t[0], t[1]))
        fp = new_fp(ref)
        orient(fp, rot, s is bot)
        move_bbox_to(fp, x, y)
        s.add(x, y, w, h)
        placed[ref] = fp
        if z is None:
            spill.append(ref)

    # --- feste Positionen ---
    # Oberseite: ESP links, USB-C rechts (Buchse nach rechts, Pads innen)
    fix("U1", False, 0, lambda w, h: (EDGE, (H - h) / 2))
    fix("J1", False, facing_rot("J1", False, set(), "left"), lambda w, h: (W - w, (H - h) / 2))
    # Positionen laut Wunsch beim BLICK AUF DIE UNTERSEITE: LED-Pads oben links, Taster oben rechts.
    # In der Draufsicht von oben (Koordinaten hier) ist das gespiegelt:
    # Seitentaster oben links, Stößel zum oberen Rand (bündig); in der Unterseiten-Ansicht oben rechts
    fix("SW2", True, facing_rot("SW2", True, None, "up"), lambda w, h: (EDGE, 0.0))
    # LED-Pads oben rechts
    fix("TP13", True, 0, lambda w, h: (W - EDGE - w, EDGE))
    fix("TP14", True, 0, lambda w, h: (W - EDGE - 2 * w - GAP, EDGE))

    # --- Funktionsgruppen (Zonen in Platinenkoordinaten, Draufsicht von oben) ---
    groups = [
        (top, (13.5, 0, 17.5, H), ["C10", "C11", "R11", "C12", "R12", "R13", "R14"]),       # ESP-Beschaltung
        (bot, (14.5, 0, W, 7.0), ["U4", "R16", "C13", "C14", "R15"]),                       # LED-Treiber
        (bot, (4.5, 0, 16.0, 7.0), ["U3", "L1", "C7", "C8", "C5", "C6"]),                   # Buck-Boost
        (bot, (0, 4.0, 7.0, 8.0), ["C15"]),                                                 # Taster
        (bot, (0, 6.5, 11.5, H), ["TP9", "TP10", "TP11", "F1",                              # Akku, NTC, Messung
                                   "R9", "R10", "C4", "J4"]),
        (bot, (10.0, 6.5, W, H), ["Q1", "U2", "Q3", "Q2", "D1", "C3", "C1", "R3",           # Lader + Power-Path
                                  "R5", "C2", "R6", "R7", "R8", "R4", "R1", "R2"]),
    ]
    spill = []

    def area_of(ref):
        fp = new_fp(ref)
        orient(fp, 0, False)
        _, _, w, h = cy_bbox(fp)
        return w * h

    grouped = set()
    for side, zone, refs in groups:
        for ref in sorted(refs, key=area_of, reverse=True):
            pack(ref, side, zone)
            grouped.add(ref)
    rest = [r for r in comps if r not in placed and r not in grouped]
    for ref in sorted(rest, key=area_of, reverse=True):
        pack(ref, bot, None)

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
    print("außerhalb der Gruppe:", ", ".join(spill) if spill else "-")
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
