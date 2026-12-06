"""
Minimaler Generator für KiCad-Schaltpläne (.kicad_sch).

- Symbole werden aus den installierten KiCad-Bibliotheken kopiert (inkl. abgeleiteter Symbole).
- Verbindungen entstehen über Netzlabels direkt an den Pin-Enden (keine Drähte).
- Ziel: reproduzierbarer, per kicad-cli prüfbarer Schaltplan.
"""
import os
import re
import uuid

KICAD_SYM_DIR = os.environ.get(
    "KICAD_SYMBOL_DIR", r"C:/Program Files/KiCad/10.0/share/kicad/symbols"
)
SCH_VERSION = "20250114"


def _uid():
    return str(uuid.uuid4())


def _block_end(s, i):
    """Index der schließenden Klammer zum '(' bei s[i] (Strings beachtet)."""
    depth = 0
    in_str = False
    j = i
    while j < len(s):
        c = s[j]
        if in_str:
            if c == "\\":
                j += 2
                continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    raise ValueError("unbalanced")


def _children(block):
    """Direkte Kind-Ausdrücke eines Blocks '(head ... )'."""
    out = []
    i = block.find("(", 1)
    while i != -1 and i < len(block) - 1:
        j = _block_end(block, i)
        out.append(block[i : j + 1])
        i = block.find("(", j + 1)
        # nur direkte Kinder: Text zwischen Kindern enthält keine '(' außer neuen Kindern
    return out


class SymbolLib:
    _cache = {}

    def __init__(self, libname):
        path = os.path.join(KICAD_SYM_DIR, libname + ".kicad_sym")
        with open(path, encoding="utf-8") as f:
            s = f.read()
        self.name = libname
        self.symbols = {}
        root_start = s.find("(kicad_symbol_lib")
        for ch in _children(s[root_start : _block_end(s, root_start) + 1]):
            m = re.match(r'\(symbol "([^"]+)"', ch)
            if m:
                self.symbols[m.group(1)] = ch

    @classmethod
    def get(cls, libname):
        if libname not in cls._cache:
            cls._cache[libname] = SymbolLib(libname)
        return cls._cache[libname]

    def flat(self, name):
        """Symbolblock ohne 'extends' (abgeleitete Symbole aufgelöst)."""
        blk = self.symbols[name]
        m = re.search(r'\(extends "([^"]+)"\)', blk)
        if not m:
            return blk
        parent = self.flat(m.group(1))
        pname = re.match(r'\(symbol "([^"]+)"', parent).group(1)
        def key(prop):
            return re.match(r'\(property "([^"]*)"', prop).group(1)

        d_props = [c for c in _children(blk) if c.startswith("(property")]
        d_keys = {key(c) for c in d_props}
        p_children = _children(parent)
        head = '(symbol "%s"' % name
        parts = []
        props_done = False
        for c in p_children:
            if c.startswith("(property"):
                if not props_done:
                    parts.extend(d_props)
                    props_done = True
                # Eigenschaften des Elternsymbols behalten, die das abgeleitete nicht setzt
                if key(c) not in d_keys:
                    parts.append(c)
                continue
            if c.startswith('(symbol "%s_' % pname):
                c = c.replace('(symbol "%s_' % pname, '(symbol "%s_' % name, 1)
            parts.append(c)
        return head + "\n" + "\n".join(parts) + "\n)"


class LibSymbol:
    def __init__(self, lib_id):
        self.lib_id = lib_id
        libname, name = lib_id.split(":", 1)
        self.block = SymbolLib.get(libname).flat(name)
        self.pins = {}  # number -> list of (x, y, rot)
        for sub in re.finditer(r'\(symbol "%s_(\d+)_(\d+)"' % re.escape(name), self.block):
            unit = int(sub.group(1))
            if unit > 1:
                continue
            sblk = self.block[sub.start() : _block_end(self.block, sub.start()) + 1]
            for pm in re.finditer(r"\(pin \w+ \w+", sblk):
                pblk = sblk[pm.start() : _block_end(sblk, pm.start()) + 1]
                at = re.search(r"\(at ([-\d.]+) ([-\d.]+) (\d+)\)", pblk)
                num = re.search(r'\(number "([^"]*)"', pblk).group(1)
                self.pins.setdefault(num, []).append(
                    (float(at.group(1)), float(at.group(2)), int(at.group(3)))
                )
        self.ref_prefix = re.search(r'\(property "Reference" "([^"]*)"', self.block).group(1)

    def embedded(self):
        libname, name = self.lib_id.split(":", 1)
        return self.block.replace('(symbol "%s"' % name, '(symbol "%s"' % self.lib_id, 1)


class Schematic:
    def __init__(self, project, title, rev="0.1", date="", paper="A2"):
        self.project = project
        self.title = title
        self.rev = rev
        self.date = date
        self.paper = paper
        self.uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, "lichterkette/" + project))
        self.libsyms = {}
        self.items = []
        self.parts = []  # (ref, value, lib_id, footprint, nets)
        self.label_points = {}  # (x,y) -> net
        self.lcsc = {}  # ref -> LCSC-Teilenummer (für die JLCPCB-BOM)

    def _u(self, *key):
        """Deterministische UUID: gleiche Eingabe -> gleiche UUID (stabile Verknüpfung Schaltplan <-> Platine)."""
        return str(uuid.uuid5(uuid.UUID(self.uuid), "/".join(str(k) for k in key)))

    def _lib(self, lib_id):
        if lib_id not in self.libsyms:
            self.libsyms[lib_id] = LibSymbol(lib_id)
        return self.libsyms[lib_id]

    @staticmethod
    def _fmt(v):
        return ("%.4f" % v).rstrip("0").rstrip(".")

    def _prop(self, key, val, x, y, hide=False, justify=None):
        eff = "(font (size 1.27 1.27))"
        if justify:
            eff += " (justify %s)" % justify
        if hide:
            eff += " (hide yes)"
        val = val.replace('"', '\\"')
        return '(property "%s" "%s" (at %s %s 0) (effects %s))' % (
            key, val, self._fmt(x), self._fmt(y), eff)

    def text(self, s, x, y, size=2.0):
        s = s.replace('"', '\\"').replace("\n", "\\n")
        self.items.append(
            '(text "%s" (exclude_from_sim no) (at %s %s 0) (effects (font (size %s %s) (bold yes)) (justify left bottom)) (uuid "%s"))'
            % (s, self._fmt(x), self._fmt(y), size, size, self._u("text", s)))

    def part(self, ref, lib_id, value, x, y, nets, footprint="", datasheet="", mpn="", dnp=False, on_board=True,
             in_bom=True):
        """
        nets: dict pin_number -> net name | None (= no_connect)
        Alle Pins müssen zugeordnet sein (Prüfung).
        """
        ls = self._lib(lib_id)
        missing = set(ls.pins) - set(nets)
        extra = set(nets) - set(ls.pins)
        if missing or extra:
            raise ValueError("%s: fehlende Pins %s, unbekannte Pins %s" % (ref, sorted(missing), sorted(extra)))
        if not footprint:
            m = re.search(r'\(property "Footprint" "([^"]*)"', ls.block)
            footprint = m.group(1) if m else ""
        if not datasheet:
            m = re.search(r'\(property "Datasheet" "([^"]*)"', ls.block)
            datasheet = m.group(1) if m else ""

        props = [
            self._prop("Reference", ref, x + 2.54, y - 1.27 - self._half_height(ls), justify="left"),
            self._prop("Value", value, x + 2.54, y + 1.27 - self._half_height(ls), justify="left"),
            self._prop("Footprint", footprint, x, y, hide=True),
            self._prop("Datasheet", datasheet, x, y, hide=True),
        ]
        if mpn:
            props.append(self._prop("MPN", mpn, x, y, hide=True))
        if ref in self.lcsc:
            props.append(self._prop("LCSC", self.lcsc[ref], x, y, hide=True))
        pins = " ".join('(pin "%s" (uuid "%s"))' % (n, self._u("pin", ref, n)) for n in ls.pins)
        self.items.append(
            '(symbol (lib_id "%s") (at %s %s 0) (unit 1) (exclude_from_sim no) (in_bom %s) (on_board %s) (dnp %s) (uuid "%s")\n  %s\n  %s\n  (instances (project "%s" (path "/%s" (reference "%s") (unit 1)))))'
            % (lib_id, self._fmt(x), self._fmt(y), "yes" if in_bom else "no", "yes" if on_board else "no",
               "yes" if dnp else "no", self._u("sym", ref),
               "\n  ".join(props), pins, self.project, self.uuid, ref))

        for num, net in nets.items():
            for (px, py, rot) in ls.pins[num]:
                ax, ay = round(x + px, 4), round(y - py, 4)
                if net is None:
                    self.items.append('(no_connect (at %s %s) (uuid "%s"))' % (self._fmt(ax), self._fmt(ay), self._u("nc", ref, num, ax, ay)))
                    continue
                key = (ax, ay)
                if key in self.label_points:
                    if self.label_points[key] != net:
                        raise ValueError("%s Pin %s: Punkt %s schon Netz %s" % (ref, num, key, self.label_points[key]))
                    continue
                self.label_points[key] = net
                # Label zeigt vom Bauteil weg
                angle = {0: 180, 180: 0, 90: 270, 270: 90}[rot]
                just = "right" if angle in (180, 270) else "left"
                # Globale Labels: Netzname ohne "/"-Präfix, passt 1:1 zu den Netznamen der Platine
                self.items.append(
                    '(global_label "%s" (shape passive) (at %s %s %d) (fields_autoplaced yes) '
                    '(effects (font (size 1.27 1.27)) (justify %s)) (uuid "%s") '
                    '(property "Intersheetrefs" "${INTERSHEET_REFS}" (at %s %s 0) '
                    '(effects (font (size 1.27 1.27)) (hide yes))))'
                    % (net, self._fmt(ax), self._fmt(ay), angle, just, self._u("lbl", ref, num, ax, ay),
                       self._fmt(ax), self._fmt(ay)))
        self.parts.append((ref, value, lib_id, footprint, dict(nets)))

    @staticmethod
    def _half_height(ls):
        ys = [p[1] for pl in ls.pins.values() for p in pl]
        return max(abs(v) for v in ys) if ys else 2.54

    def save(self, path):
        libs = "\n".join(ls.embedded() for ls in self.libsyms.values())
        out = [
            '(kicad_sch (version %s) (generator "lk_kisch") (generator_version "10.0")' % SCH_VERSION,
            '(uuid "%s")' % self.uuid,
            '(paper "%s")' % self.paper,
            '(title_block (title "%s") (date "%s") (rev "%s"))' % (self.title, self.date, self.rev),
            "(lib_symbols\n%s\n)" % libs,
        ]
        out.extend(self.items)
        out.append('(sheet_instances (path "/" (page "1")))')
        out.append("(embedded_fonts no)")
        out.append(")")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(out) + "\n")
