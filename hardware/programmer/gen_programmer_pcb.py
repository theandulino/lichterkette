"""
Platine des Programmierboards: 30 x 18 mm, 2 Lagen, nur oben bestückt.
USB-C am rechten Rand, Pogo-Pins links. Nutzt die Hilfsfunktionen aus ../tools/gen_pcb.py.

    & "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" hardware/programmer/gen_programmer_pcb.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import pcbnew  # noqa: E402
import gen_pcb as G  # noqa: E402

G.SCH = os.path.join(HERE, "programmer.kicad_sch")
G.PCB = os.path.join(HERE, "programmer.kicad_pcb")
G.W, G.H = 30.0, 18.0
G.EDGE = 0.3
G.GAP = 0.4
mm = G.mm


def main():
    comps, nets = G.load_netlist()
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(2)
    ds = board.GetDesignSettings()
    ds.m_CopperEdgeClearance = mm(0.3)
    nc = ds.m_NetSettings.GetDefaultNetclass()
    nc.SetClearance(mm(0.2))
    nc.SetTrackWidth(mm(0.25))
    nc.SetViaDiameter(mm(0.6))
    nc.SetViaDrill(mm(0.3))

    outline = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_RECT)
    outline.SetStart(pcbnew.VECTOR2I(mm(G.OX), mm(G.OY)))
    outline.SetEnd(pcbnew.VECTOR2I(mm(G.OX + G.W), mm(G.OY + G.H)))
    outline.SetLayer(pcbnew.Edge_Cuts)
    outline.SetWidth(mm(0.05))
    board.Add(outline)

    netobj = {}
    for name in sorted(set(nets.values())):
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        netobj[name] = ni

    top = G.Side("oben")
    placed, failed = {}, []

    def new_fp(ref):
        c = comps[ref]
        fp = G.load_fp(c["fp"])
        fp.SetReference(ref)
        fp.SetValue(c["value"])
        fp.SetPath(pcbnew.KIID_PATH(c["path"]))
        fp.SetParent(board)
        return fp

    def put(ref, rot, x, y):
        fp = new_fp(ref)
        G.orient(fp, rot, False)
        _, _, w, h = G.cy_bbox(fp)
        x = x(w, h) if callable(x) else x
        y = y(w, h) if callable(y) else y
        G.move_bbox_to(fp, x, y)
        top.add(x, y, w, h)
        placed[ref] = fp

    # USB-C rechts, Buchse nach außen
    best = None
    for rot in (0, 90, 180, 270):
        fp = new_fp("J1")
        G.orient(fp, rot, False)
        bx, by, bw, bh = G.cy_bbox(fp)
        px = sum(pcbnew.ToMM(p.GetPosition().x) for p in fp.Pads() if p.GetNumber()) / \
            max(1, sum(1 for p in fp.Pads() if p.GetNumber()))
        score = (px - bx) / bw
        if best is None or score < best[0]:
            best = (score, rot)
    put("J1", best[1], lambda w, h: G.W - w, lambda w, h: (G.H - h) / 2)
    # Pogo-Pins links mittig (mit Abstand zum Rand zum Festhalten)
    put("J2", 90, 1.5, lambda w, h: (G.H - h) / 2)

    def area_of(ref):
        fp = new_fp(ref)
        G.orient(fp, 0, False)
        _, _, w, h = G.cy_bbox(fp)
        return w * h

    for ref in sorted((r for r in comps if r not in placed), key=area_of, reverse=True):
        best = None
        for rot in (0, 90):
            fp = new_fp(ref)
            G.orient(fp, rot, False)
            _, _, w, h = G.cy_bbox(fp)
            pos = top.spot(w, h)
            if pos and (best is None or (pos[1], pos[0]) < (best[1][1], best[1][0])):
                best = (rot, pos)
        if not best:
            failed.append(ref)
            continue
        put(ref, best[0], best[1][0], best[1][1])

    for ref, fp in placed.items():
        fp.Reference().SetVisible(False)  # Bezeichner nur auf der Fab-Lage (Bestückungsplan)
        board.Add(fp)
        for pad in fp.Pads():
            n = nets.get((ref, pad.GetNumber()))
            if n:
                pad.SetNet(netobj[n])

    pcbnew.SaveBoard(G.PCB, board)
    print("Programmierboard %.0f x %.0f mm: %d Teile, Belegung %.0f %%, kein Platz: %s"
          % (G.W, G.H, len(placed), top.area() / (G.W * G.H) * 100, ", ".join(failed) or "-"))

    rpt = os.path.join(tempfile.gettempdir(), "lk_drc_p.json")
    subprocess.run([G.KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "-o", rpt, G.PCB],
                   capture_output=True)
    d = json.load(open(rpt, encoding="utf-8"))
    counts = {}
    for v in d.get("violations", []):
        counts[v["type"]] = counts.get(v["type"], 0) + 1
    print("DRC:", counts, "| nicht verbunden (ungeroutet):", len(d.get("unconnected_items", [])))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
