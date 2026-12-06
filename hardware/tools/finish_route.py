"""
Nachrouter für die letzten offenen Verbindungen (nach Freerouting).

Rastert die Platine (alle Kupferlagen) in 0,05-mm-Zellen, sperrt fremdes Kupfer inkl. Abstand,
sucht per A* den kürzesten Weg (Lagenwechsel über Vias) und legt Leiterbahnen/Vias an.
Danach werden die GND-Flächen neu gefüllt; geprüft wird mit der KiCad-DRC.

    & "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" hardware/tools/finish_route.py main
"""
import heapq
import math
import os
import sys

import pcbnew

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import route  # noqa: E402

G = 0.05            # Rastermaß mm
VIA_COST = 25.0     # Kosten eines Lagenwechsels (in Rasterschritten)
RIP_UP = False      # experimentell: fremde Leiterbahnen entfernen und neu verlegen


def mm(v):
    return pcbnew.FromMM(v)


class Grid:
    def __init__(self, board):
        bb = board.GetBoardEdgesBoundingBox()
        self.x0, self.y0 = bb.GetLeft(), bb.GetTop()
        self.nx = int(pcbnew.ToMM(bb.GetWidth()) / G) + 1
        self.ny = int(pcbnew.ToMM(bb.GetHeight()) / G) + 1
        self.layers = list(board.GetEnabledLayers().CuStack())

    def pos(self, i, j):
        return pcbnew.VECTOR2I(self.x0 + mm(i * G), self.y0 + mm(j * G))

    def cell(self, p):
        return (int(round(pcbnew.ToMM(p.x - self.x0) / G)), int(round(pcbnew.ToMM(p.y - self.y0) / G)))


def blocked_mask(board, grid, net, layer, inflate, edge):
    """Zellen, in denen eine Leiterbahnmitte (bzw. Via-Mitte) mit Abstand 'inflate' nicht liegen darf."""
    blk = set()
    acc = mm(inflate)
    items = []
    for t in board.GetTracks():
        if t.GetNetCode() != net and (t.IsOnLayer(layer)):
            items.append(t)
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetCode() != net and p.IsOnLayer(layer):
                items.append(p)
    for it in items:
        bb = it.GetBoundingBox()
        i0, j0 = grid.cell(pcbnew.VECTOR2I(bb.GetLeft() - acc, bb.GetTop() - acc))
        i1, j1 = grid.cell(pcbnew.VECTOR2I(bb.GetRight() + acc, bb.GetBottom() + acc))
        for i in range(max(0, i0), min(grid.nx, i1 + 1)):
            for j in range(max(0, j0), min(grid.ny, j1 + 1)):
                if (i, j) in blk:
                    continue
                q = grid.pos(i, j)
                hit = it.HitTest(q, acc) if not isinstance(it, pcbnew.PAD) else it.HitTest(q, acc, layer)
                if hit:
                    blk.add((i, j))
    e = int(math.ceil(edge / G))
    for i in range(grid.nx):
        for j in range(grid.ny):
            if i < e or j < e or i >= grid.nx - e or j >= grid.ny - e:
                blk.add((i, j))
    return blk


def hole_mask(board, grid, drill, hole_clr=0.25):
    """Zellen, in denen keine neue Via sitzen darf (Loch-zu-Loch-Abstand, auch gleiches Netz)."""
    blk = set()
    for t in board.GetTracks():
        if t.GetClass() != "PCB_VIA":
            continue
        r = pcbnew.ToMM(t.GetDrill()) / 2 + drill / 2 + hole_clr + 0.02
        ci, cj = grid.cell(t.GetPosition())
        n = int(math.ceil(r / G))
        for i in range(ci - n, ci + n + 1):
            for j in range(cj - n, cj + n + 1):
                if math.hypot((i - ci) * G, (j - cj) * G) <= r:
                    blk.add((i, j))
    return blk


def pad_cells(grid, pad, layer):
    bb = pad.GetBoundingBox()
    i0, j0 = grid.cell(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
    i1, j1 = grid.cell(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
    out = []
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            if pad.HitTest(grid.pos(i, j), 0, layer):
                out.append((i, j))
    # Mitte zuerst
    c = grid.cell(pad.GetPosition())
    out.sort(key=lambda q: abs(q[0] - c[0]) + abs(q[1] - c[1]))
    return out


def astar(grid, starts, goals, free, via_free):
    """Knoten (layer_index, i, j). free[l] = gesperrte Zellen je Lage, via_free = gesperrt für Vias."""
    goal_set = set(goals)
    gx = sum(g[1] for g in goals) / len(goals)
    gy = sum(g[2] for g in goals) / len(goals)

    def h(n):
        return math.hypot(n[1] - gx, n[2] - gy)

    openq, came, cost = [], {}, {}
    for s in starts:
        cost[s] = 0.0
        heapq.heappush(openq, (h(s), s))
    steps = [(1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1),
             (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)]
    while openq:
        _, n = heapq.heappop(openq)
        if n in goal_set:
            path = [n]
            while path[-1] in came:
                path.append(came[path[-1]])
            return path[::-1]
        l, i, j = n
        nbrs = []
        for di, dj, c in steps:
            m = (l, i + di, j + dj)
            if 0 <= m[1] < grid.nx and 0 <= m[2] < grid.ny and (m in goal_set or (m[1], m[2]) not in free[l]):
                nbrs.append((m, c))
        if (i, j) not in via_free:
            for l2 in range(len(grid.layers)):
                if l2 != l:
                    nbrs.append(((l2, i, j), VIA_COST))
        for m, c in nbrs:
            nc = cost[n] + c
            if nc < cost.get(m, 1e18):
                cost[m] = nc
                came[m] = n
                heapq.heappush(openq, (nc + h(m), m))
    return None


def add_path(board, grid, path, net, width, via_d, via_drill):
    """Pfad in Leiterbahnen (zusammengefasste gerade Stücke) und Vias umsetzen."""
    segs, vias = 0, 0
    k = 0
    while k < len(path) - 1:
        l, i, j = path[k]
        if path[k + 1][0] != l:  # Lagenwechsel
            v = pcbnew.PCB_VIA(board)
            v.SetPosition(grid.pos(i, j))
            v.SetWidth(mm(via_d))
            v.SetDrill(mm(via_drill))
            v.SetNet(net)
            board.Add(v)
            vias += 1
            k += 1
            continue
        # gerade Strecke gleicher Richtung zusammenfassen
        d = (path[k + 1][1] - i, path[k + 1][2] - j)
        e = k + 1
        while e + 1 < len(path) and path[e + 1][0] == l and (path[e + 1][1] - path[e][1], path[e + 1][2] - path[e][2]) == d:
            e += 1
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(grid.pos(i, j))
        t.SetEnd(grid.pos(path[e][1], path[e][2]))
        t.SetWidth(mm(width))
        t.SetLayer(grid.layers[l])
        t.SetNet(net)
        board.Add(t)
        segs += 1
        k = e
    return segs, vias


def courtyard_box(fp):
    fp.BuildCourtyardCaches()
    poly = fp.GetCourtyard(pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd)
    return poly.BBox() if poly.OutlineCount() else fp.GetBoundingBox(False, False)


def relocate(board, grid, ends, p, clr):
    """Ist ein Ende ein 2-poliges Kleinteil (R/C), dieses neben das andere Ende versetzen und routen."""
    for k in (0, 1):
        pad, target = ends[k], ends[1 - k]
        fp = pad.GetParentFootprint()
        if fp.GetReference()[0] not in "RC" or len([q for q in fp.Pads() if q.GetNumber()]) != 2:
            continue
        other = [q for q in fp.Pads() if q.GetNumber() and q.GetNumber() != pad.GetNumber()][0]
        layer = pcbnew.B_Cu if fp.IsFlipped() else pcbnew.F_Cu
        # alle Leiterbahnen am Teil prüfen: nur erlaubt, wenn keine dranhängen (sonst bliebe Müll)
        old = fp.GetPosition()
        old_rot = fp.GetOrientationDegrees()
        masks = {q.GetNetCode(): blocked_mask(board, grid, q.GetNetCode(), layer, clr, 0.35)
                 for q in (pad, other)}
        others = [f for f in board.GetFootprints() if f is not fp and f.IsFlipped() == fp.IsFlipped()]
        boxes = [courtyard_box(f) for f in others]
        tc = target.GetPosition()
        cands = []
        for di in range(-60, 61, 2):
            for dj in range(-60, 61, 2):
                c = pcbnew.VECTOR2I(tc.x + mm(di * G), tc.y + mm(dj * G))
                cands.append((math.hypot(di, dj), c))
        cands.sort(key=lambda t: t[0])
        why = {"courtyard": 0, "pad": 0, "weg": 0}
        for _, c in cands[:3000]:
            for rot in (0, 90, 180, 270):
                fp.SetPosition(c)
                fp.SetOrientationDegrees(rot)
                cb = courtyard_box(fp)
                if any(cb.Intersects(b) for b in boxes):
                    why["courtyard"] += 1
                    continue
                ok = True
                for q in (pad, other):
                    cells = pad_cells(grid, q, layer)
                    if not cells or any(cell in masks[q.GetNetCode()] for cell in cells):
                        ok = False
                        break
                if not ok:
                    why["pad"] += 1
                    continue
                # Weg vom versetzten Pad zum Ziel suchen
                w = p["signal_width"]
                net = pad.GetNetCode()
                free = [blocked_mask(board, grid, net, L, clr + w / 2, 0.35) for L in grid.layers]
                via_blk = set()
                for L in grid.layers:
                    via_blk |= blocked_mask(board, grid, net, L, max(clr + p["via"][0] / 2, 0.25 + p["via"][1] / 2) + 0.02, 0.35 + p["via"][0] / 2)
                via_blk |= hole_mask(board, grid, p["via"][1])
                starts = [(li, i, j) for li, L in enumerate(grid.layers) if pad.IsOnLayer(L)
                          for (i, j) in pad_cells(grid, pad, L)[:4]]
                goals = [(li, i, j) for li, L in enumerate(grid.layers) if target.IsOnLayer(L)
                         for (i, j) in pad_cells(grid, target, L)]
                path = astar(grid, starts, goals, free, via_blk)
                if path:
                    s_, v_ = add_path(board, grid, path, pad.GetNet(), w, p["via"][0], p["via"][1])
                    print("versetzt: %s nach (%.2f, %.2f) mm, Drehung %d; geroutet %s (%d Stücke, %d Vias)"
                          % (fp.GetReference(), pcbnew.ToMM(c.x) - 100, pcbnew.ToMM(c.y) - 100, rot,
                             pad.GetNetname(), s_, v_))
                    return True
                why["weg"] += 1
        print("  versetzen von", fp.GetReference(), "gescheitert:", why)
        fp.SetPosition(old)
        fp.SetOrientationDegrees(old_rot)
    return False


def parse_ends(u, pads):
    ends = []
    for it in u["items"]:
        desc = it["description"]  # z. B. "Pad 4 [RXD0] von J4 auf B.Cu"
        try:
            num = desc.split()[1]
            ref = desc.split(" von ")[1].split()[0]
        except IndexError:
            continue
        if (ref, num) in pads:
            ends.append(pads[(ref, num)])
    return ends


def try_route(board, grid, ends, p, clr):
    vd, vdr = p["via"]
    net = ends[0].GetNetCode()
    netname = ends[0].GetNetname()
    width = p["power_width"] if netname in p["power"] else p["signal_width"]
    for w in dict.fromkeys((width, max(p["signal_width"], min(width, 0.2)), p["signal_width"])):
        free = [blocked_mask(board, grid, net, L, clr + w / 2, 0.35) for L in grid.layers]
        via_blk = set()
        for L in grid.layers:
            via_blk |= blocked_mask(board, grid, net, L, max(clr + vd / 2, 0.25 + vdr / 2) + 0.02, 0.35 + vd / 2)
        via_blk |= hole_mask(board, grid, vdr)
        starts = [(li, i, j) for li, L in enumerate(grid.layers) if ends[0].IsOnLayer(L)
                  for (i, j) in pad_cells(grid, ends[0], L)[:4]]
        goals = [(li, i, j) for li, L in enumerate(grid.layers) if ends[1].IsOnLayer(L)
                 for (i, j) in pad_cells(grid, ends[1], L)]
        path = astar(grid, starts, goals, free, via_blk)
        if path:
            s_, v_ = add_path(board, grid, path, ends[0].GetNet(), w, vd, vdr)
            print("  geroutet: %-12s Breite %.2f mm, %d Stücke, %d Vias" % (netname, w, s_, v_))
            return True
    return False


def rip_up(board, ends, radius):
    """Fremde Leiterbahnen/Vias in der Nähe der beiden Enden entfernen (werden später neu verlegt)."""
    net = ends[0].GetNetCode()
    ripped = set()
    for t in list(board.GetTracks()):
        if t.GetNetCode() == net:
            continue
        for e in ends:
            if t.HitTest(e.GetPosition(), mm(radius)):
                ripped.add(t.GetNetname())
                board.RemoveNative(t)
                break
    return ripped


def main(name):
    p = route.PROFILES[name]
    path = p["pcb"]
    board = pcbnew.LoadBoard(path)
    for z in list(board.Zones()):
        if not z.GetIsRuleArea():
            board.RemoveNative(z)
    route.setup_netclasses(board, p)
    pcbnew.SaveBoard(path, board)
    clr = p["clearance"] + 0.01
    fails = {}

    for rnd in range(1, 9 if RIP_UP else 2):
        _, unconnected = route.drc(path)
        print("Runde %d: %d offen" % (rnd, len(unconnected)))
        if not unconnected:
            break
        board = pcbnew.LoadBoard(path)
        grid = Grid(board)
        pads = {(fp.GetReference(), pd.GetNumber()): pd for fp in board.GetFootprints() for pd in fp.Pads()}
        for u in unconnected:
            ends = parse_ends(u, pads)
            if len(ends) != 2:
                print("  übersprungen:", [i["description"][:40] for i in u["items"]])
                continue
            netname = ends[0].GetNetname()
            if try_route(board, grid, ends, p, clr) or relocate(board, grid, ends, p, clr):
                continue
            fails[netname] = fails.get(netname, 0) + 1
            if not RIP_UP:
                print("  %s: kein Weg (von Hand verlegen)" % netname)
                continue
            ripped = rip_up(board, ends, 0.6 + 0.4 * fails[netname])
            print("  %s blockiert -> entferne Leiterbahnen von %s" % (netname, ", ".join(sorted(ripped)) or "-"))
            if not try_route(board, grid, ends, p, clr):
                print("  %s auch danach ohne Weg" % netname)
        pcbnew.SaveBoard(path, board)

    board = pcbnew.LoadBoard(path)
    route.add_gnd_zones(board, p["gnd_layers"])
    pcbnew.SaveBoard(path, board)
    counts, unconnected = route.drc(path)
    print("DRC:", counts, "| nicht verbunden:", len(unconnected))
    for u in unconnected:
        print("  offen:", " / ".join(i["description"][:50] for i in u["items"]))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "main")
