#!/usr/bin/env python3
"""
Lichterketten-Emulator: verhält sich im Netz wie echte Ketten mit der Firmware (API v1, docs/api.md).

- HTTP-API mit allen Endpunkten, Signaturprüfung (HMAC-SHA256, Zeitfenster, Replay-Schutz) und Koppeln
- mDNS/DNS-SD-Antworten für "_lichter._tcp" -> die App findet die Ketten im WLAN
- simulierter Akku (2x NiMH), USB/Laden, Taster, Timer
- Webseite je Kette mit animierter virtueller Lichterkette: http://<PC>:<port>/

Nur Python-Standardbibliothek (für --arduino zusätzlich pyserial).

    python tools/emulator.py                                  # 1 Kette auf Port 8080
    python tools/emulator.py --count 3 --group Wohnzimmer     # 3 Ketten (8080-8082)
    python tools/emulator.py --chain antiparallel --speed 60  # Akku 60x schneller
    python tools/emulator.py --arduino COM3                   # echte LEDs am Arduino Uno (tools/arduino_led)
    python tools/lkctl.py 127.0.0.1:8080 state

Windows fragt beim ersten Start, ob Python ins Netzwerk darf: "Private Netzwerke" erlauben,
sonst findet die App auf dem Handy den Emulator nicht.
"""
import argparse
import hashlib
import hmac
import json
import math
import os
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FW = "0.2.0-emu"
STATE_DIR = os.path.join(os.path.expanduser("~"), ".lichterkette-emu")
CAP_MAH = 2000.0   # Standard-Kapazität einer Zelle, per config "capacity_mah" änderbar
CHG_MA = 250.0
BASE_MA, LED_MA, V_OUT, BOOST_EFF, CHARGE_EFF = 4.0, 40.0, 3.3, 0.85, 0.8   # wie Kconfig / lk_battery.c
EFFECTS = ("static", "breathe", "blink", "alternate")
# Ruhespannung 2 NiMH-Zellen (mV) <-> % (wie lk_battery.c)
CURVE = [(2760, 100), (2700, 95), (2660, 90), (2620, 80), (2590, 70), (2560, 60), (2530, 50),
         (2500, 40), (2470, 30), (2440, 20), (2380, 10), (2300, 5), (2100, 0)]


def now_ms():
    return int(time.time() * 1000)


def pct_to_mv(pct):
    for (mv_hi, p_hi), (mv_lo, p_lo) in zip(CURVE, CURVE[1:]):
        if pct >= p_lo:
            return int(mv_lo + (pct - p_lo) * (mv_hi - mv_lo) / max(1, p_hi - p_lo))
    return CURVE[-1][0]


def fx_value(fx_type, p):
    """Wahrgenommene Helligkeit (Hälfte A, Hälfte B) 0..1 für Phase p (wie lk_led.c)."""
    if fx_type == "breathe":
        v = 0.08 + 0.92 * (0.5 - 0.5 * math.cos(2 * math.pi * p))
        return v, v
    if fx_type == "alternate":
        v = 0.5 - 0.5 * math.cos(2 * math.pi * p)
        return v, 1 - v
    if fx_type == "blink":
        return (1.0, 1.0) if p < 0.5 else (0.0, 0.0)
    return 1.0, 1.0


class ApiError(Exception):
    def __init__(self, status, code, msg):
        super().__init__(msg)
        self.status, self.code, self.msg = status, code, msg


class Chain:
    """Zustand einer emulierten Kette."""

    def __init__(self, name, group, chain_type, port, battery, speed):
        self.port = port
        self.id = hashlib.sha1(("emu-%s-%d" % (name, port)).encode()).hexdigest()[:12]
        self.host = "lichter-" + self.id[6:]
        self.speed = speed
        self.lock = threading.Lock()
        self.cfg = {"name": name, "group": group, "chain": chain_type,
                    "tz": "CET-1CEST,M3.5.0,M10.5.0/3", "low_mv": 2300, "cutoff_mv": 2100,
                    "capacity_mah": int(CAP_MAH)}
        self.on = False
        self.brightness = 50
        self.effect = {"type": "static", "period_ms": 4000, "start": now_ms()}
        self.key = None
        self.timers = []
        self.load()
        self.pair_until = time.time() + 600 if self.key is None else 0  # wie nach der BLE-Einrichtung
        self.recent = []
        self.mah = self.cap() * battery / 100.0
        self.usb = False
        self.charge_done = False
        self.off_sleep = False      # Soft-Off / Unterspannung (Deep-Sleep)
        self.identify_until = 0.0
        self.show_level = 0
        self.show_until = 0.0
        self.started = time.time()
        self.last_tick = time.time()
        self.time_synced = True     # der PC hat eine Uhrzeit

    # ---------- Persistenz (Schlüssel, Name, Gruppe, Timer überleben einen Neustart) ----------
    def path(self):
        return os.path.join(STATE_DIR, self.id + ".json")

    def load(self):
        try:
            d = json.load(open(self.path(), encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.key = bytes.fromhex(d["key"]) if d.get("key") else None
        self.cfg.update(d.get("cfg", {}))
        self.timers = d.get("timers", [])

    def save(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(self.path(), "w", encoding="utf-8") as f:
            json.dump({"key": self.key.hex() if self.key else None, "cfg": self.cfg, "timers": self.timers}, f)

    # ---------- Simulation ----------
    def cap(self):
        return float(self.cfg.get("capacity_mah", CAP_MAH))

    def expected_load(self, on, brightness, fx_type, low=False):
        """Mittleres Tastverhältnis über eine Effektperiode (wie lk_led_expected_load)."""
        if not on or brightness == 0:
            return 0.0
        lim, base = (0.3 if low else 1.0), brightness / 100.0
        n = 1 if fx_type == "static" else 64
        tot = 0.0
        for i in range(n):
            a, b = fx_value(fx_type, (i + 0.5) / n)
            pa, pb = min(base * a, lim), min(base * b, lim)
            tot += pa ** 2.2 if self.cfg["chain"] == "single" else (pa ** 2.2 + pb ** 2.2) / 2
        return tot / n

    def load_fraction(self, low=None):
        if self.off_sleep:
            return 0.0
        if low is None:
            low = self.battery()["low"]
        return self.expected_load(self.on, self.brightness, self.effect["type"], low)

    def bat_ma(self, load):
        v = pct_to_mv(self.mah / self.cap() * 100) / 1000.0
        return (BASE_MA + load * LED_MA) * V_OUT / (max(v, 1.8) * BOOST_EFF)

    def tick(self):
        t = time.time()
        dt_h = (t - self.last_tick) / 3600.0 * self.speed
        self.last_tick = t
        if self.usb:
            if not self.charge_done:
                self.mah += CHG_MA * CHARGE_EFF * dt_h
                if self.mah >= self.cap():
                    self.mah, self.charge_done = self.cap(), True
        else:
            self.mah -= self.bat_ma(self.load_fraction()) * dt_h
            if self.mah <= 0:
                self.mah = 0.0
            if self.battery()["mv"] < self.cfg["cutoff_mv"]:
                self.on = False
                self.off_sleep = True                         # Unterspannung: Deep-Sleep bis USB
        if self.usb and self.off_sleep and self.mah > 0.05 * self.cap():
            self.off_sleep = False                            # USB weckt auf

    def battery(self, estimates=False):
        pct = int(round(self.mah / self.cap() * 100))
        mv = pct_to_mv(pct) + (60 if self.usb and not self.charge_done else 0)
        charging = self.usb and not self.charge_done
        b = {"mv": mv, "pct": pct, "usb": self.usb, "charging": charging,
             "full": self.usb and self.charge_done, "low": (not self.usb) and mv < self.cfg["low_mv"]}
        if estimates:   # wie lk_battery_estimate()
            load = self.load_fraction(b["low"])
            mins = lambda mah, ma: int(round(mah / ma * 60)) if ma > 0.01 else None
            b.update(mah=int(round(self.mah)), capacity_mah=int(self.cap()),
                     ma=int(CHG_MA) if charging else (0 if self.usb else -int(round(self.bat_ma(load)))),
                     runtime_min=mins(self.mah, self.bat_ma(load)),
                     runtime_max_min=mins(self.mah, self.bat_ma(self.expected_load(True, 100, "static", b["low"]))),
                     runtime_off_min=mins(self.mah, self.bat_ma(0.0)))
            if charging:
                b["charge_min"] = mins(self.cap() - self.mah, CHG_MA * CHARGE_EFF)
            b = {k: v for k, v in b.items() if v is not None}
        return b

    def state_json(self):
        fx = {"type": self.effect["type"]}
        if fx["type"] != "static":
            fx.update(period_ms=self.effect["period_ms"], start=self.effect["start"])
        return {"on": self.on, "brightness": self.brightness, "effect": fx, "battery": self.battery(True)}

    def info_json(self):
        return {"id": self.id, "name": self.cfg["name"], "group": self.cfg["group"], "fw": FW, "api": 1,
                "chain": self.cfg["chain"], "paired": self.key is not None,
                "pairing_open": time.time() < self.pair_until, "time_synced": self.time_synced,
                "rssi": -55, "uptime_s": int(time.time() - self.started)}

    # ---------- Authentifizierung (wie lk_auth.c) ----------
    def check_auth(self, method, path, headers, body):
        if self.key is None:
            return  # nicht gekoppelt: CONFIG_LK_AUTH_ALLOW_UNPAIRED
        t, sig = headers.get("X-LK-Time"), headers.get("X-LK-Sig")
        if not t or not sig or not t.isdigit():
            raise ApiError(401, "unauthorized", "missing header or time out of window")
        if abs(now_ms() - int(t)) > 30000:
            raise ApiError(401, "unauthorized", "missing header or time out of window")
        mac = hmac.new(self.key, method.encode() + b"\n" + path.encode() + b"\n" + t.encode() + b"\n" + body,
                       hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, sig.lower()):
            raise ApiError(401, "unauthorized", "bad signature")
        if mac[:16] in self.recent:
            raise ApiError(401, "unauthorized", "bad signature")
        self.recent = (self.recent + [mac[:16]])[-16:]

    # ---------- Taster (wie main.c on_button) ----------
    def button(self, action):
        if self.off_sleep and action != "hold10":
            if action == "short" and self.battery()["mv"] >= self.cfg["cutoff_mv"]:
                self.off_sleep, self.on = False, True   # Taster weckt aus "Aus"
            return
        if action == "short":
            self.on = not self.on
        elif action == "double":
            self.show_level = max(1, (self.battery()["pct"] + 19) // 20)
            self.show_until = time.time() + 0.7 * self.show_level + 0.5
        elif action == "triple":
            self.pair_until = time.time() + 300
            self.identify_until = time.time() + 1.5
        elif action == "long":
            order = [e for e in EFFECTS if e != "alternate" or self.cfg["chain"] == "antiparallel"]
            i = (order.index(self.effect["type"]) + 1) % len(order) if self.effect["type"] in order else 0
            self.effect = {"type": order[i], "period_ms": 1000 if order[i] == "blink" else 4000, "start": now_ms()}
            self.on = True
        elif action == "hold3":
            self.on = False
            self.off_sleep = True       # Soft-Off
        elif action == "hold10":
            self.key = None
            self.timers = []
            self.pair_until = time.time() + 600
            self.off_sleep = False
            self.save()

    # ---------- Timer (wie lk_timers.c, lokale Zeit des PCs) ----------
    def run_timers(self, minute, wd, minute_start):
        for t in self.timers:
            if not t.get("enabled", True):
                continue
            on_m = int(t["on"][:2]) * 60 + int(t["on"][3:])
            off_m = int(t["off"][:2]) * 60 + int(t["off"][3:])
            days = t.get("days", [])
            if minute == on_m and (wd + 1) in days and not self.off_sleep:
                fx = dict(t.get("effect", {"type": "static"}))
                fx.setdefault("period_ms", 1000 if fx["type"] == "blink" else 4000)
                fx["start"] = minute_start
                self.on, self.brightness, self.effect = True, t.get("brightness", 60), fx
            if minute == off_m:
                start_day = wd if off_m > on_m else (wd + 6) % 7
                if (start_day + 1) in days:
                    self.on = False


def parse_effect(j, chain_type):
    if not isinstance(j, dict) or j.get("type") not in EFFECTS:
        raise ApiError(400, "unknown_effect", "invalid state")
    if j["type"] == "alternate" and chain_type != "antiparallel":
        raise ApiError(400, "unsupported_effect", "invalid state")
    p = j.get("period_ms", 1000 if j["type"] == "blink" else 4000)
    if not isinstance(p, (int, float)) or not 200 <= p <= 600000:
        raise ApiError(400, "invalid_value", "invalid state")
    start = j.get("start", now_ms())
    return {"type": j["type"], "period_ms": int(p), "start": int(start)}


def make_handler(chain):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            print("[%s] %s" % (chain.cfg["name"], fmt % args))

        def send_json(self, obj, status=200, ctype="application/json"):
            data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)

        def body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def handle_api(self, method):
            path = self.path
            raw = self.body()
            with chain.lock:
                chain.tick()
                if chain.off_sleep and path.startswith("/api/") and not path.startswith("/api/v1/emu"):
                    # Kette ist im Deep-Sleep (aus / Akku leer): im echten WLAN nicht erreichbar
                    self.send_json({"error": "offline", "message": "Kette ist aus (Deep-Sleep)"}, 503)
                    return
                if method == "GET":
                    if path == "/api/v1/info":
                        return self.send_json(chain.info_json())
                    if path == "/api/v1/state":
                        return self.send_json(chain.state_json())
                    if path == "/api/v1/config":
                        return self.send_json(chain.cfg)
                    if path == "/api/v1/timers":
                        return self.send_json({"timers": chain.timers})
                    raise ApiError(404, "not_found", "not found")

                if path == "/api/v1/pair" and method == "POST":
                    j = json.loads(raw or b"{}")
                    key = j.get("key", "")
                    if not (isinstance(key, str) and len(key) == 64 and all(c in "0123456789abcdefABCDEF" for c in key)):
                        raise ApiError(400, "invalid_value", "key must be 64 hex chars")
                    if chain.key is not None and time.time() >= chain.pair_until:
                        raise ApiError(403, "pairing_closed", "pairing window closed")
                    chain.key = bytes.fromhex(key)
                    chain.pair_until = 0
                    chain.identify_until = time.time() + 1.5
                    chain.save()
                    return self.send_json({"paired": True})

                if len(raw) > 3072 and path != "/api/v1/ota":
                    raise ApiError(413, "too_large", "body too large")
                chain.check_auth(method, path, self.headers, raw)

                if path == "/api/v1/state" and method == "POST":
                    try:
                        j = json.loads(raw or b"{}")
                    except ValueError:
                        raise ApiError(400, "invalid_json", "body must be a JSON object")
                    if "on" in j:
                        if not isinstance(j["on"], bool):
                            raise ApiError(400, "invalid_value", "invalid state")
                        chain.on = j["on"]
                    if "brightness" in j:
                        b = j["brightness"]
                        if not isinstance(b, (int, float)) or not 0 <= b <= 100:
                            raise ApiError(400, "invalid_value", "invalid state")
                        chain.brightness = int(b)
                    if "effect" in j:
                        chain.effect = parse_effect(j["effect"], chain.cfg["chain"])
                    return self.send_json(chain.state_json())
                if path == "/api/v1/config" and method == "PUT":
                    j = json.loads(raw or b"{}")
                    c = dict(chain.cfg)
                    for k in ("name", "group", "tz"):
                        if k in j:
                            if not isinstance(j[k], str) or len(j[k].encode()) > (63 if k == "tz" else 31) \
                                    or (k == "name" and not j[k]):
                                raise ApiError(400, "invalid_value", "invalid config")
                            c[k] = j[k]
                    if "chain" in j:
                        if j["chain"] not in ("single", "antiparallel"):
                            raise ApiError(400, "invalid_value", "invalid config")
                        c["chain"] = j["chain"]
                        if c["chain"] == "single" and chain.effect["type"] == "alternate":
                            chain.effect["type"] = "static"
                    for k, lo, hi in (("low_mv", 2100, 2600), ("cutoff_mv", 1900, 2400), ("capacity_mah", 500, 3000)):
                        if k in j:
                            if not isinstance(j[k], int) or not lo <= j[k] <= hi:
                                raise ApiError(400, "invalid_value", "invalid config")
                            c[k] = j[k]
                    if c["cutoff_mv"] >= c["low_mv"]:
                        raise ApiError(400, "invalid_value", "invalid config")
                    if c["capacity_mah"] != chain.cfg.get("capacity_mah"):
                        chain.mah *= c["capacity_mah"] / chain.cap()   # Prozentwert bleibt gleich
                    chain.cfg = c
                    chain.save()
                    MDNS.announce()
                    return self.send_json(chain.cfg)
                if path == "/api/v1/timers" and method == "PUT":
                    j = json.loads(raw or b"{}")
                    ts = j.get("timers")
                    if not isinstance(ts, list) or len(ts) > 8:
                        raise ApiError(400, "invalid_value", "invalid timers")
                    out = []
                    for t in ts:
                        try:
                            for k in ("on", "off"):
                                h, m = t[k].split(":")
                                assert 0 <= int(h) <= 23 and 0 <= int(m) <= 59 and len(t[k]) == 5
                            assert all(1 <= d <= 7 for d in t["days"])
                            assert 1 <= t["brightness"] <= 100
                            fx = parse_effect(t.get("effect", {"type": "static"}), chain.cfg["chain"])
                        except (KeyError, ValueError, AssertionError, TypeError, AttributeError):
                            raise ApiError(400, "invalid_value", "invalid timers")
                        out.append({"enabled": t.get("enabled", True) is not False, "days": sorted(set(t["days"])),
                                    "on": t["on"], "off": t["off"], "brightness": int(t["brightness"]),
                                    "effect": {"type": fx["type"], **({} if fx["type"] == "static"
                                                                      else {"period_ms": fx["period_ms"]})}})
                    chain.timers = out
                    chain.save()
                    return self.send_json({"timers": chain.timers})
                if path == "/api/v1/identify" and method == "POST":
                    chain.identify_until = time.time() + 1.5
                    return self.send_json({"ok": True})
                if path in ("/api/v1/reboot", "/api/v1/wifi/reset") and method == "POST":
                    if path.endswith("reset"):
                        chain.button("hold10")
                    chain.started = time.time()
                    return self.send_json({"ok": True})
                if path == "/api/v1/ota" and method == "POST":
                    print("[%s] OTA empfangen: %d Bytes (verworfen, Emulator)" % (chain.cfg["name"], len(raw)))
                    return self.send_json({"ok": True, "reboot": True})
                raise ApiError(404, "not_found", "not found")

        def dispatch(self, method):
            try:
                if self.path == "/" and method == "GET":
                    return self.send_json(PAGE.encode(), ctype="text/html; charset=utf-8")
                if self.path == "/emu/status" and method == "GET":
                    with chain.lock:
                        chain.tick()
                        return self.send_json({**chain.state_json(), "info": chain.info_json(),
                                               "sleep": chain.off_sleep,
                                               "identify": time.time() < chain.identify_until,
                                               "show_level": chain.show_level if time.time() < chain.show_until else 0})
                if self.path.startswith("/emu/") and method == "POST":
                    j = json.loads(self.body() or b"{}")
                    with chain.lock:
                        if self.path == "/emu/button":
                            chain.button(j.get("action", "short"))
                        elif self.path == "/emu/usb":
                            chain.usb = bool(j.get("on"))
                            chain.charge_done = chain.usb and chain.mah >= chain.cap()
                    return self.send_json({"ok": True})
                self.handle_api(method)
            except ApiError as e:
                self.send_json({"error": e.code, "message": e.msg}, e.status)
            except ValueError:
                self.send_json({"error": "invalid_json", "message": "body must be a JSON object"}, 400)

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

        def do_PUT(self):
            self.dispatch("PUT")

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT")
            self.end_headers()

    return Handler


# ======================================================================== mDNS / DNS-SD
class Mdns:
    """Minimaler mDNS-Responder für _lichter._tcp.local (RFC 6762/6763)."""
    GROUP, PORT = "224.0.0.251", 5353
    SERVICE = "_lichter._tcp.local"

    def __init__(self):
        self.chains = []
        self.ip = None
        self.sock = None

    @staticmethod
    def local_ip():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))  # sendet nichts, wählt nur die Schnittstelle
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
        finally:
            s.close()

    @staticmethod
    def enc_name(name):
        out = b""
        for label in name.rstrip(".").split("."):
            b = label.encode()
            out += bytes([len(b)]) + b
        return out + b"\0"

    @staticmethod
    def read_name(data, off):
        labels, jumped, end = [], False, off
        for _ in range(64):
            n = data[off]
            if n == 0:
                off += 1
                break
            if n & 0xC0 == 0xC0:
                ptr = ((n & 0x3F) << 8) | data[off + 1]
                if not jumped:
                    end = off + 2
                off, jumped = ptr, True
                continue
            labels.append(data[off + 1:off + 1 + n].decode(errors="replace"))
            off += 1 + n
        return ".".join(labels), (end if jumped else off)

    def rr(self, name, rtype, rdata, ttl=120, flush=False):
        return self.enc_name(name) + struct.pack("!HHIH", rtype, 0x8001 if flush else 1, ttl, len(rdata)) + rdata

    def instance(self, c):
        return "%s.%s" % (c.cfg["name"].replace(".", " "), self.SERVICE)

    def records(self, c):
        txt = b"".join(bytes([len(s)]) + s for s in (
            ("id=" + c.id).encode(), ("name=" + c.cfg["name"]).encode(), ("group=" + c.cfg["group"]).encode(),
            ("fw=" + FW).encode(), b"api=1", ("chain=" + c.cfg["chain"]).encode()))
        host = c.host + ".local"
        return {
            "PTR": self.rr(self.SERVICE, 12, self.enc_name(self.instance(c)), 4500),
            "SRV": self.rr(self.instance(c), 33, struct.pack("!HHH", 0, 0, c.port) + self.enc_name(host), flush=True),
            "TXT": self.rr(self.instance(c), 16, txt, 4500, flush=True),
            "A": self.rr(host, 1, socket.inet_aton(self.ip), flush=True),
        }

    def packet(self, answers, additionals=()):
        return struct.pack("!HHHHHH", 0, 0x8400, 0, len(answers), 0, len(additionals)) + b"".join(answers) \
            + b"".join(additionals)

    def start(self, ip=None):
        self.ip = ip or self.local_ip()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", self.PORT))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                     socket.inet_aton(self.GROUP) + socket.inet_aton(self.ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        self.sock = s
        threading.Thread(target=self.loop, daemon=True).start()
        threading.Thread(target=self.announcer, daemon=True).start()

    def announce(self):
        if not self.sock:
            return
        # ein Paket pro Kette: wie echte Geräte, und unter der MTU (fragmentierte Multicast-
        # Pakete verwerfen viele WLANs/Handys, ab ca. 6 Ketten in einem Paket fand die App nichts)
        for c in self.chains:
            r = self.records(c)
            self.sock.sendto(self.packet([r[k] for k in ("PTR", "SRV", "TXT", "A")]), (self.GROUP, self.PORT))

    def announcer(self):
        for delay in (0.2, 1, 2, 4, 60):
            time.sleep(delay)
            self.announce()
        while True:
            time.sleep(120)
            self.announce()

    def loop(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(9000)
                self.handle(data, addr)
            except Exception:  # noqa: BLE001  - fremde Pakete dürfen den Responder nicht stoppen
                continue

    def handle(self, data, addr):
        _, flags, qd = struct.unpack("!HHH", data[:6])
        if flags & 0x8000 or qd == 0:
            return  # Antworten anderer Geräte
        off, unicast = 12, False
        # Antworten je Kette sammeln (None = gemeinsame), dann ein Paket pro Kette senden
        per = {}
        for _ in range(qd):
            name, off = self.read_name(data, off)
            qtype, qclass = struct.unpack("!HH", data[off:off + 4])
            off += 4
            unicast |= bool(qclass & 0x8000)
            lname = name.lower()
            for c in self.chains:
                r = self.records(c)
                answers, extra = per.setdefault(c.id, ([], []))
                if lname == self.SERVICE and qtype in (12, 255):
                    answers.append(r["PTR"])
                    extra += [r["SRV"], r["TXT"], r["A"]]
                elif lname == self.instance(c).lower():
                    if qtype in (33, 255):
                        answers.append(r["SRV"])
                        extra.append(r["A"])
                    if qtype in (16, 255):
                        answers.append(r["TXT"])
                elif lname == (c.host + ".local").lower() and qtype in (1, 255):
                    answers.append(r["A"])
            if lname == "_services._dns-sd._udp.local" and qtype in (12, 255) and self.chains:
                per.setdefault(None, ([], []))[0].append(
                    self.rr("_services._dns-sd._udp.local", 12, self.enc_name(self.SERVICE), 4500))
        for answers, extra in per.values():
            if not answers:
                continue
            extra = [e for e in dict.fromkeys(extra) if e not in answers]
            pkt = self.packet(list(dict.fromkeys(answers)), extra)
            self.sock.sendto(pkt, (self.GROUP, self.PORT))
            if unicast or addr[1] != self.PORT:
                self.sock.sendto(pkt, addr)


MDNS = Mdns()


def timer_loop(chains):
    last = None
    while True:
        lt = time.localtime()
        minute = lt.tm_hour * 60 + lt.tm_min
        if minute != last:
            last = minute
            start = (now_ms() // 60000) * 60000
            for c in chains:
                with c.lock:
                    c.tick()
                    c.run_timers(minute, lt.tm_wday, start)
        time.sleep(1)


# ======================================================================== Arduino
def to_duty(perceived, full):
    """Wahrgenommene Helligkeit 0..1 -> Einschaltdauer 0..full (wie to_duty in lk_led.c)."""
    if perceived <= 0:
        return 0
    return max(1, int(round(min(1.0, perceived ** 2.2) * full)))


class ArduinoDriver:
    """Spielt das Licht einer emulierten Kette auf echten LEDs am Arduino Uno ab
    (Sketch tools/arduino_led). Rechnet wie die Emulator-Webseite: Helligkeit, An/Aus und
    Effektwechsel werden über FADE_MS überblendet, dazu Identify- und Akku-Blinken.
    Schickt 50x pro Sekunde "A B\\n" (Einschaltdauer der Hälften in 1/10000 der PWM-Periode)."""

    FADE_MS = 400.0
    STEPS = 10000
    HZ = 50

    def __init__(self, chain, port, baud=115200):
        try:
            import serial  # pyserial
        except ImportError:
            raise SystemExit("Für --arduino wird pyserial gebraucht:  python -m pip install pyserial")
        self.serial_mod = serial
        self.chain, self.port, self.baud = chain, port, baud
        self.ser = None
        self.env = 0.0
        self.cur = self.old = self.cur_key = None
        self.mix_t = 0
        self.last = None
        self.warned = False

    def open(self):
        self.ser = self.serial_mod.serial_for_url(self.port, baudrate=self.baud, timeout=0, write_timeout=1)
        # Der Uno startet beim Öffnen der Schnittstelle neu (Bootloader ~1,5 s)
        time.sleep(2)
        self.ser.reset_input_buffer()

    @staticmethod
    def wave(e, t_ms):
        if e["type"] == "static":
            return fx_value("static", 0)
        period = max(200, e.get("period_ms") or 4000)
        return fx_value(e["type"], ((t_ms - e.get("start", 0)) % period) / period)

    def levels(self):
        """(Hälfte A, Hälfte B) als wahrgenommene Helligkeit 0..1 und ob die Kette antiparallel ist."""
        c = self.chain
        t, t_ms = time.time(), now_ms()
        dt = 0.0 if self.last is None else min((t - self.last) * 1000, 100.0)
        self.last = t
        with c.lock:
            on = c.on and not c.off_sleep
            bri, eff, low = c.brightness, dict(c.effect), c.battery()["low"]
            anti = c.cfg["chain"] == "antiparallel"
            ident = t < c.identify_until
            show = c.show_level if t < c.show_until else 0
        target = min(bri / 100.0, 0.3 if low else 1.0) if on else 0.0
        self.env += (target - self.env) * (1 - math.exp(-3 * dt / self.FADE_MS))
        if abs(target - self.env) < 0.002:
            self.env = target                  # Fade fertig (exakt aus statt "fast aus")
        key = json.dumps(eff, sort_keys=True)
        if key != self.cur_key:
            self.old, self.cur, self.cur_key, self.mix_t = self.cur, eff, key, t_ms
        w = min(1.0, (t_ms - self.mix_t) / self.FADE_MS) if self.old else 1.0
        na, nb = self.wave(self.cur, t_ms)
        if w < 1:
            oa, ob = self.wave(self.old, t_ms)
            na, nb = oa + (na - oa) * w, ob + (nb - ob) * w
        if ident:
            a = b = 0.0 if (t_ms // 250) % 2 else 1.0
        elif show:
            a = b = 0.0 if (t_ms // 350) % 2 else 1.0
        else:
            a, b = self.env * na, self.env * nb
        return a, b, anti

    def frame(self):
        a, b, anti = self.levels()
        if anti:   # beide Hälften teilen sich die Periode (wie DUTY_HALF in der Firmware)
            return to_duty(a, self.STEPS // 2), to_duty(b, self.STEPS // 2)
        return to_duty(a, self.STEPS), 0

    def run(self):
        while True:
            try:
                if self.ser is None:
                    self.open()
                    self.warned = False
                    print("Arduino an %s verbunden, spielt %s ab" % (self.port, self.chain.cfg["name"]))
                da, db = self.frame()
                self.ser.write(b"%d %d\n" % (da, db))
                self.ser.read(self.ser.in_waiting or 0)   # Begrüßung o. Ä. verwerfen
            except (OSError, self.serial_mod.SerialException) as e:
                if self.ser is not None:
                    print("Arduino an %s getrennt (%s), neuer Versuch alle 3 s" % (self.port, e))
                    try:
                        self.ser.close()
                    except Exception:  # noqa: BLE001
                        pass
                elif not self.warned:
                    print("Arduino an %s nicht erreichbar (%s), neuer Versuch alle 3 s" % (self.port, e))
                self.warned = True
                self.ser = None
                time.sleep(3)
                continue
            time.sleep(1.0 / self.HZ)


# ======================================================================== Webseite
PAGE = r"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lichterketten-Emulator</title>
<style>
 :root { color-scheme: light dark; --bg:#14161a; --fg:#e8e6e3; --muted:#9aa0a6; --card:#1d2026; --line:#2c3038; }
 body { margin:0; font:15px/1.4 system-ui, sans-serif; background:var(--bg); color:var(--fg); }
 main { max-width:860px; margin:0 auto; padding:24px; }
 h1 { font-size:20px; margin:0 0 4px; } .muted { color:var(--muted); }
 .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; margin-top:16px; }
 svg { width:100%; height:auto; display:block; }
 .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
 button { background:#2b3040; color:var(--fg); border:1px solid var(--line); border-radius:8px; padding:8px 12px; cursor:pointer; font:inherit; }
 button:hover { background:#353b4e; } .on { background:#5a4a16; border-color:#8a7220; }
 .kv { display:grid; grid-template-columns:auto 1fr; gap:4px 16px; } .kv div:nth-child(odd) { color:var(--muted); }
 .bat { height:10px; background:var(--line); border-radius:5px; overflow:hidden; width:180px; }
 .bat > div { height:100%; background:#5cb85c; }
 .bat.charging > div { background:linear-gradient(90deg,#2e9d4f,#7ee08f,#2e9d4f); background-size:200% 100%;
   animation:flow 1.2s linear infinite; }
 @keyframes flow { from { background-position:200% 0; } to { background-position:0 0; } }
 .badge { display:inline-block; margin-left:8px; padding:2px 10px; border-radius:12px; font-size:13px;
   background:#1f3d27; color:#8be09b; border:1px solid #2e9d4f; }
</style></head><body><main>
<h1 id="name">Lichterkette</h1>
<div class="muted" id="sub">Emulator</div>
<div class="card"><svg id="chain" viewBox="0 0 800 90" aria-label="Virtuelle Lichterkette"></svg></div>
<div class="card kv" id="kv"></div>
<div class="card">
 <div class="muted" style="margin-bottom:8px">Taster</div>
 <div class="row">
  <button data-a="short">Kurz (an/aus)</button><button data-a="double">Doppelklick (Akku)</button>
  <button data-a="triple">3× (Koppeln)</button><button data-a="long">1–3 s (Effekt)</button>
  <button data-a="hold3">3–10 s (Aus)</button><button data-a="hold10">≥ 10 s (Werksreset)</button>
 </div>
 <div class="row" style="margin-top:12px"><button id="usb">USB einstecken</button></div>
</div>
<p class="muted">Diese Seite ist nur der Emulator. Steuern wie bei echten Ketten: App oder <code>tools/lkctl.py</code>.</p>
</main>
<script>
const N = 30, GAMMA = 2.2;
let st = null;
const svg = document.getElementById('chain');
let leds = '';
for (let i = 0; i < N; i++) {
  const x = 15 + i * (770 / (N - 1)), y = 45 + Math.sin(i / 2.2) * 18;
  if (i) leds += `<line x1="${15 + (i-1)*(770/(N-1))}" y1="${45 + Math.sin((i-1)/2.2)*18}" x2="${x}" y2="${y}" stroke="#555" stroke-width="2"/>`;
  leds += `<circle id="g${i}" cx="${x}" cy="${y}" r="13" fill="#ffb300" opacity="0"/><circle id="l${i}" cx="${x}" cy="${y}" r="6" fill="#3a3a3a"/>`;
}
svg.innerHTML = leds;
function fx(type, p) {
  if (type === 'breathe') { const v = 0.08 + 0.92 * (0.5 - 0.5 * Math.cos(2 * Math.PI * p)); return [v, v]; }
  if (type === 'alternate') { const v = 0.5 - 0.5 * Math.cos(2 * Math.PI * p); return [v, 1 - v]; }
  if (type === 'blink') return p < 0.5 ? [1, 1] : [0, 0];
  return [1, 1];
}
// Wie die Firmware (LEDC-Hardware-Fade, Standard 400 ms): Helligkeit, An/Aus und Effektwechsel
// werden weich überblendet statt zu springen.
const FADE_MS = 400;
let env = 0, lastT = 0, curFx = null, oldFx = null, mixT = 0;
function wave(e, t) {
  const period = Math.max(200, e.period_ms || 4000);
  const ph = e.type === 'static' ? 0 : (((t - (e.start || 0)) % period) + period) % period / period;
  return fx(e.type, ph);
}
function frame() {
  if (st) {
    const t = Date.now(), dt = lastT ? Math.min(t - lastT, 100) : 0;
    lastT = t;
    let a = 0, b = 0;
    // Hüllkurve: Ziel = Helligkeit (oder 0 bei aus), exponentiell angenähert (~95 % nach FADE_MS)
    const lim = st.battery.low ? 0.3 : 1;
    const target = (st.on && !st.sleep) ? Math.min(st.brightness / 100, lim) : 0;
    env += (target - env) * (1 - Math.exp(-3 * dt / FADE_MS));
    // Effektwechsel überblenden
    const key = JSON.stringify(st.effect);
    if (!curFx || JSON.stringify(curFx) !== key) {
      oldFx = curFx; curFx = JSON.parse(key); mixT = t;
    }
    const w = oldFx ? Math.min(1, (t - mixT) / FADE_MS) : 1;
    let [na, nb] = wave(curFx, t);
    if (w < 1) {
      const [oa, ob] = wave(oldFx, t);
      na = oa + (na - oa) * w; nb = ob + (nb - ob) * w;
    }
    if (st.identify) { a = b = (Math.floor(t / 250) % 2) ? 0 : 1; }
    else if (st.show_level) { a = b = (Math.floor(t / 350) % 2) ? 0 : 1; }
    else { a = env * na; b = env * nb; }
    const anti = st.info.chain === 'antiparallel';
    for (let i = 0; i < N; i++) {
      const v = (anti && i % 2) ? b : a;          // antiparallel: jede zweite LED ist Hälfte B
      const duty = Math.pow(v, GAMMA);            // wie die PWM der Firmware
      document.getElementById('g' + i).setAttribute('opacity', (duty * 0.8).toFixed(3));
      document.getElementById('l' + i).setAttribute('fill', v > 0.01 ? `rgb(255,${180 + 60*v|0},${80*v|0})` : '#3a3a3a');
    }
  }
  requestAnimationFrame(frame);
}
async function poll() {
  try {
    st = await (await fetch('/emu/status')).json();
    const i = st.info, bt = st.battery;
    document.getElementById('name').innerHTML = i.name + (i.group ? ' · ' + i.group : '') +
      (bt.charging ? '<span class="badge">⚡ lädt</span>' : bt.full ? '<span class="badge">✓ Akku voll</span>' : '');
    document.getElementById('sub').textContent = `Emulator · ID ${i.id} · Firmware ${i.fw} · ${i.chain === 'antiparallel' ? 'antiparallel' : 'einfach'}`;
    document.getElementById('kv').innerHTML =
      `<div>Licht</div><div>${st.sleep ? 'aus (Deep-Sleep)' : st.on ? 'an, ' + st.brightness + ' %' : 'aus'}</div>` +
      `<div>Effekt</div><div>${st.effect.type}${st.effect.period_ms ? ' (' + (st.effect.period_ms/1000).toFixed(1) + ' s)' : ''}</div>` +
      `<div>Akku</div><div class="row"><div class="bat${bt.charging ? ' charging' : ''}"><div style="width:${bt.pct}%"></div></div> ${bt.pct} % · ${(bt.mv/1000).toFixed(2)} V${bt.charging ? ' · ⚡ lädt (USB)' : bt.full ? ' · ✓ voll (USB)' : bt.low ? ' · schwach' : ''}</div>` +
      `<div>Gekoppelt</div><div>${i.paired ? 'ja' : 'nein'}${i.pairing_open ? ' · Kopplungsfenster offen' : ''}</div>`;
    const u = document.getElementById('usb');
    u.textContent = bt.usb ? 'USB abziehen' : 'USB einstecken'; u.classList.toggle('on', bt.usb);
  } catch (e) {}
}
document.querySelectorAll('[data-a]').forEach(b => b.onclick = () =>
  fetch('/emu/button', {method: 'POST', body: JSON.stringify({action: b.dataset.a})}).then(poll));
document.getElementById('usb').onclick = () =>
  fetch('/emu/usb', {method: 'POST', body: JSON.stringify({on: !(st && st.battery.usb)})}).then(poll);
setInterval(poll, 250); poll(); frame();
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description="Lichterketten-Emulator (API v1)")
    ap.add_argument("--count", type=int, default=1, help="Anzahl Ketten (Ports ab --port)")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--name", default="Emu", help="Name; bei mehreren Ketten wird 1, 2, ... angehängt")
    ap.add_argument("--group", default="")
    ap.add_argument("--chain", choices=["single", "antiparallel"], default="single")
    ap.add_argument("--battery", type=float, default=80, help="Start-Akkustand in %%")
    ap.add_argument("--speed", type=float, default=1, help="Zeitraffer für den Akku (z. B. 60)")
    ap.add_argument("--ip", help="IP für mDNS (Standard: automatisch)")
    ap.add_argument("--no-mdns", action="store_true")
    ap.add_argument("--arduino", metavar="PORT", help="echte LEDs am Arduino Uno (tools/arduino_led), z. B. COM3")
    ap.add_argument("--arduino-chain", type=int, default=1, metavar="N",
                    help="welche Kette der Arduino abspielt (1 = erste, Standard)")
    a = ap.parse_args()
    if a.arduino and not 1 <= a.arduino_chain <= a.count:
        ap.error("--arduino-chain muss zwischen 1 und --count liegen")

    chains = []
    for i in range(a.count):
        name = a.name if a.count == 1 else "%s %d" % (a.name, i + 1)
        c = Chain(name, a.group, a.chain, a.port + i, a.battery, a.speed)
        srv = ThreadingHTTPServer(("0.0.0.0", c.port), make_handler(c))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        chains.append(c)
    MDNS.chains = chains
    if not a.no_mdns:
        try:
            MDNS.start(a.ip)
        except OSError as e:
            print("mDNS nicht verfügbar (%s) - die App findet die Ketten dann nicht automatisch" % e)
    threading.Thread(target=timer_loop, args=(chains,), daemon=True).start()
    drv = ArduinoDriver(chains[a.arduino_chain - 1], a.arduino) if a.arduino else None

    ip = MDNS.ip or Mdns.local_ip()
    print("Lichterketten-Emulator, Firmware %s" % FW)
    for c in chains:
        print("  %-14s http://%s:%d/   (mDNS: %s.local, ID %s, %s)" % (
            c.cfg["name"], ip, c.port, c.host, c.id, "gekoppelt" if c.key else "Kopplungsfenster 10 min offen"))
    print("Beenden mit Strg+C")
    if drv:
        threading.Thread(target=drv.run, daemon=True).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
