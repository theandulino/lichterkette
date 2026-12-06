#!/usr/bin/env python3
"""
lkctl - Lichterkette per Kommandozeile steuern (API v1, siehe docs/api.md). Nur Python-Standardbibliothek.

    python tools/lkctl.py genkey                       # Haushaltsschlüssel erzeugen (~/.lichterkette.key)
    python tools/lkctl.py lichter-a1b2c3.local info
    python tools/lkctl.py lichter-a1b2c3.local pair    # Kopplungsfenster muss offen sein
    python tools/lkctl.py lichter-a1b2c3.local on --brightness 40
    python tools/lkctl.py lichter-a1b2c3.local off
    python tools/lkctl.py lichter-a1b2c3.local effect breathe --period 3000
    python tools/lkctl.py lichter-a1b2c3.local config --name Fenster --group Wohnzimmer
    python tools/lkctl.py lichter-a1b2c3.local timer 17:00 23:00 --brightness 60
    python tools/lkctl.py lichter-a1b2c3.local ota firmware/build/lichterkette.bin
"""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

KEY_FILE = os.path.join(os.path.expanduser("~"), ".lichterkette.key")


def load_key():
    if not os.path.exists(KEY_FILE):
        return None
    return bytes.fromhex(open(KEY_FILE, encoding="ascii").read().strip())


def sign(key, method, path, body):
    t = str(int(time.time() * 1000))
    msg = method.encode() + b"\n" + path.encode() + b"\n" + t.encode() + b"\n" + body
    return t, hmac.new(key, msg, hashlib.sha256).hexdigest()


def request(host, method, path, payload=None, raw=None, signed=True, timeout=10):
    body = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else b"")
    headers = {"Content-Type": "application/octet-stream" if raw is not None else "application/json"}
    key = load_key()
    if signed and key and method != "GET":
        t, sig = sign(key, method, path, body)
        headers["X-LK-Time"], headers["X-LK-Sig"] = t, sig
    req = urllib.request.Request("http://%s%s" % (host, path), data=body if method != "GET" else None,
                                 method=method, headers=headers)
    for attempt in range(2):  # Ketten schlafen im Light-Sleep: einmal wiederholen
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            sys.exit("HTTP %d: %s" % (e.code, e.read().decode(errors="replace")))
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt:
                sys.exit("nicht erreichbar: %s" % e)


def main():
    ap = argparse.ArgumentParser(description="Lichterkette steuern (API v1)")
    ap.add_argument("host", nargs="?", help="z. B. lichter-a1b2c3.local oder 192.168.1.50")
    ap.add_argument("cmd", choices=["genkey", "info", "state", "pair", "on", "off", "effect", "config",
                                    "timer", "timers", "identify", "reboot", "ota"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--brightness", type=int)
    ap.add_argument("--period", type=int)
    ap.add_argument("--name")
    ap.add_argument("--group")
    ap.add_argument("--chain", choices=["single", "antiparallel"])
    ap.add_argument("--capacity", type=int, help="Akkukapazität einer Zelle in mAh (500-3000)")
    ap.add_argument("--days", default="1,2,3,4,5,6,7")
    a = ap.parse_args(sys.argv[1:] if sys.argv[1:2] != ["genkey"] else ["-", "genkey"])

    if a.cmd == "genkey":
        if os.path.exists(KEY_FILE):
            sys.exit("Schlüssel existiert schon: " + KEY_FILE)
        with open(KEY_FILE, "w", encoding="ascii") as f:
            f.write(secrets.token_hex(32))
        print("Schlüssel gespeichert:", KEY_FILE)
        return
    h = a.host
    out = None
    if a.cmd == "info":
        out = request(h, "GET", "/api/v1/info")
    elif a.cmd == "state":
        out = request(h, "GET", "/api/v1/state")
    elif a.cmd == "pair":
        key = load_key() or sys.exit("erst 'genkey' ausführen")
        out = request(h, "POST", "/api/v1/pair", {"key": key.hex()}, signed=False)
    elif a.cmd in ("on", "off"):
        p = {"on": a.cmd == "on"}
        if a.brightness is not None:
            p["brightness"] = a.brightness
        out = request(h, "POST", "/api/v1/state", p)
    elif a.cmd == "effect":
        fx = {"type": a.args[0] if a.args else "static"}
        if a.period:
            fx["period_ms"] = a.period
        out = request(h, "POST", "/api/v1/state", {"on": True, "effect": fx})
    elif a.cmd == "config":
        p = {k: v for k, v in (("name", a.name), ("group", a.group), ("chain", a.chain),
                               ("capacity_mah", a.capacity)) if v}
        out = request(h, "PUT", "/api/v1/config", p) if p else request(h, "GET", "/api/v1/config")
    elif a.cmd == "timers":
        out = request(h, "GET", "/api/v1/timers")
    elif a.cmd == "timer":
        if len(a.args) != 2:
            sys.exit("timer AN AUS, z. B. timer 17:00 23:00")
        t = {"enabled": True, "days": [int(d) for d in a.days.split(",")], "on": a.args[0], "off": a.args[1],
             "brightness": a.brightness or 60}
        out = request(h, "PUT", "/api/v1/timers", {"timers": [t]})
    elif a.cmd in ("identify", "reboot"):
        out = request(h, "POST", "/api/v1/" + a.cmd)
    elif a.cmd == "ota":
        data = open(a.args[0], "rb").read()
        print("sende %d Bytes ..." % len(data))
        out = request(h, "POST", "/api/v1/ota", raw=data, timeout=120)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
