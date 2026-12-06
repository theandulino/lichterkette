"""
Routet eine platzierte Platine mit Freerouting (CLI) und füllt danach GND-Flächen.

    & "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" hardware/tools/route.py main
    & "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe" hardware/tools/route.py programmer

Umgebungsvariable FREEROUTING = Pfad zu freerouting-cli.exe (v2.6.0, github.com/freerouting/freerouting).
Ablauf: Netzklassen setzen -> Specctra-DSN exportieren -> Freerouting -> SES importieren
        -> GND-Flächen anlegen und füllen -> speichern -> DRC-Zusammenfassung.
"""
import json
import os
import subprocess
import sys
import tempfile

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
HW = os.path.normpath(os.path.join(HERE, ".."))
KICAD_CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
FREEROUTING = os.environ.get("FREEROUTING", "freerouting-cli.exe")

PROFILES = {
    "main": {
        "pcb": os.path.join(HW, "lichterkette.kicad_pcb"),
        # Nur Netze mit > 0,3 A Spitzenstrom breit. LED-Kette (< 60 mA) und CHG_SENSE (250 mA)
        # reichen mit 0,15 mm und kommen so zwischen den 0,5-mm-Pads heraus.
        "power": ["VBUS", "VSYS", "VCELL", "BAT_RAW", "GND", "+3V3", "BB_L1", "BB_L2"],
        "power_width": 0.3, "clearance": 0.15, "signal_width": 0.15, "via": (0.45, 0.2),
        "gnd_layers": ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"],
    },
    "programmer": {
        "pcb": os.path.join(HW, "programmer", "programmer.kicad_pcb"),
        "power": ["VBUS", "GND", "+3V3", "T_3V3"],
        "power_width": 0.4, "clearance": 0.15, "signal_width": 0.15, "via": (0.6, 0.3),
        "gnd_layers": ["F.Cu", "B.Cu"],
    },
}


def mm(v):
    return pcbnew.FromMM(v)


def setup_netclasses(board, p):
    ds = board.GetDesignSettings()
    ds.m_TrackMinWidth = mm(0.1)    # JLCPCB: 0,09 mm
    ds.m_MinClearance = mm(0.1)
    ds.m_MinThroughDrill = mm(0.2)
    ds.m_ViasMinSize = mm(0.4)
    ns = ds.m_NetSettings
    d = ns.GetDefaultNetclass()
    d.SetClearance(mm(p["clearance"]))
    d.SetTrackWidth(mm(p["signal_width"]))
    d.SetViaDiameter(mm(p["via"][0]))
    d.SetViaDrill(mm(p["via"][1]))
    pw = pcbnew.NETCLASS("Power")
    pw.SetTrackWidth(mm(p["power_width"]))
    pw.SetClearance(mm(p["clearance"]))
    pw.SetViaDiameter(mm(p["via"][0] + 0.1))
    pw.SetViaDrill(mm(p["via"][1] + 0.05))
    ns.SetNetclass("Power", pw)
    for n in p["power"]:
        ns.SetNetclassPatternAssignment(n, "Power")
    board.SynchronizeNetsAndNetClasses(True)


def add_gnd_zones(board, layers):
    gnd = board.FindNet("GND")
    bb = board.GetBoardEdgesBoundingBox()
    for lname in layers:
        z = pcbnew.ZONE(board)
        z.SetLayer(board.GetLayerID(lname))
        z.SetNet(gnd)
        z.SetLocalClearance(mm(0.2))
        z.SetMinThickness(mm(0.15))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        z.SetIsRuleArea(False)
        o = z.Outline()
        o.NewOutline()
        for x, y in ((bb.GetLeft(), bb.GetTop()), (bb.GetRight(), bb.GetTop()),
                     (bb.GetRight(), bb.GetBottom()), (bb.GetLeft(), bb.GetBottom())):
            o.Append(x, y)
        board.Add(z)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())


def add_edge_keepout(board, width=0.35):
    """Sperrrand für Leiterbahnen/Vias entlang der Platinenkante (Freerouting kennt die Randregel nicht)."""
    bb = board.GetBoardEdgesBoundingBox()
    l, t, r, b, w = bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom(), mm(width)
    for x0, y0, x1, y1 in ((l, t, r, t + w), (l, b - w, r, b), (l, t, l + w, b), (r - w, t, r, b)):
        z = pcbnew.ZONE(board)
        z.SetIsRuleArea(True)
        z.SetDoNotAllowTracks(True)
        z.SetDoNotAllowVias(True)
        z.SetDoNotAllowPads(False)
        z.SetDoNotAllowFootprints(False)
        z.SetDoNotAllowZoneFills(False)
        z.SetLayerSet(pcbnew.LSET.AllCuMask(board.GetCopperLayerCount()))
        o = z.Outline()
        o.NewOutline()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            o.Append(x, y)
        board.Add(z)


def drc(path):
    rpt = os.path.join(tempfile.gettempdir(), "lk_route_drc.json")
    subprocess.run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "-o", rpt, path],
                   capture_output=True)
    d = json.load(open(rpt, encoding="utf-8"))
    counts = {}
    for v in d.get("violations", []):
        counts[v["type"]] = counts.get(v["type"], 0) + 1
    return counts, d.get("unconnected_items", [])


def main(name, passes, mode="new"):
    """mode="new": frisch platzierte Platine routen.
    mode="continue": vorhandenes Routing behalten und nur die Reste weiterrouten (andere Strategie)."""
    p = PROFILES[name]
    board = pcbnew.LoadBoard(p["pcb"])
    if mode == "continue":
        # Kupferflächen entfernen (sie würden das Weiterrouten blockieren), Regelbereiche behalten
        for z in list(board.Zones()):
            if not z.GetIsRuleArea():
                board.RemoveNative(z)
    elif len(board.GetTracks()) or len(board.Zones()):
        raise RuntimeError("Platine ist schon geroutet. Erst die Platzierung neu erzeugen "
                           "(gen_pcb.py bzw. gen_programmer_pcb.py) oder mode=continue nutzen.")
    # beim Routen etwas mehr Abstand (Freerouting rundet), geprüft wird gegen p["clearance"]
    p_route = dict(p, clearance=p["clearance"] + 0.01)
    setup_netclasses(board, p_route)
    if mode != "continue":
        add_edge_keepout(board)

    work = os.path.join(tempfile.gettempdir(), "lk_route_" + name)
    os.makedirs(work, exist_ok=True)
    dsn, ses = os.path.join(work, name + ".dsn"), os.path.join(work, name + ".ses")
    if not pcbnew.ExportSpecctraDSN(board, dsn):
        raise RuntimeError("DSN-Export fehlgeschlagen")
    print("DSN:", dsn)

    args = [FREEROUTING, "-de", dsn, "-do", ses, "-mp", str(passes), "-l", "en"]
    if mode == "continue":
        args += ["-is", "prioritized"]
    r = subprocess.run(args,
                       capture_output=True, text=True, timeout=3600, cwd=work)
    tail = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-8:]
    print("\n".join("  fr> " + l[-150:] for l in tail))
    if not os.path.exists(ses):
        raise RuntimeError("Freerouting hat keine .ses geschrieben")

    if not pcbnew.ImportSpecctraSES(board, ses):
        raise RuntimeError("SES-Import fehlgeschlagen")
    setup_netclasses(board, p)
    add_gnd_zones(board, p["gnd_layers"])
    pcbnew.SaveBoard(p["pcb"], board)

    tracks = sum(1 for t in board.GetTracks() if t.GetClass() == "PCB_TRACK")
    vias = sum(1 for t in board.GetTracks() if t.GetClass() == "PCB_VIA")
    counts, unconnected = drc(p["pcb"])
    print("%s: %d Leiterbahnstücke, %d Vias" % (name, tracks, vias))
    print("DRC:", counts, "| nicht verbunden:", len(unconnected))
    for u in unconnected[:10]:
        print("  offen:", " / ".join(i["description"][:50] for i in u["items"]))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "main", int(sys.argv[2]) if len(sys.argv) > 2 else 50,
         sys.argv[3] if len(sys.argv) > 3 else "new")
