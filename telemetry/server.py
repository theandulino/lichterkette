#!/usr/bin/env python3
"""Anonyme Nutzungsstatistik der Lichterketten-App (opt-in). Nur Python-Standardbibliothek.

  POST /v1/ping   {"id":"<32 hex>","app":"0.2.0","platform":"android","chains":3,"fw":["0.2.0"]}
  GET  /v1/stats  Authorization: Bearer <LK_STATS_TOKEN>  -> Auswertung als JSON

Läuft hinter nginx (siehe nginx.conf) auf 127.0.0.1. Gespeichert wird nur der Inhalt des
Pings plus Datum in SQLite, keine IP-Adressen. Rohdaten älter als 400 Tage werden täglich gelöscht.

Umgebungsvariablen:
  LK_STATS_TOKEN  Passwort für /v1/stats (Pflicht, mind. 16 Zeichen)
  LK_DB           Pfad der Datenbank (Standard: ./telemetry.db)
  LK_LISTEN       Adresse:Port (Standard: 127.0.0.1:8787)
"""
import datetime
import hmac
import json
import os
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 1024
KEEP_DAYS = 400
PLATFORMS = {"android", "ios"}
VERSION = re.compile(r"^[0-9A-Za-z.+-]{1,24}$")
ID = re.compile(r"^[0-9a-f]{32}$")
LAST30 = "day >= date('now', '-30 days')"

SCHEMA = """
CREATE TABLE IF NOT EXISTS pings (
  day      TEXT    NOT NULL,           -- UTC-Datum, z. B. 2026-12-06
  install  TEXT    NOT NULL,           -- zufällige ID der App-Installation (32 Hex-Zeichen)
  app      TEXT    NOT NULL,           -- App-Version
  platform TEXT    NOT NULL,           -- android / ios
  chains   INTEGER NOT NULL,           -- Anzahl gefundener Ketten
  fw       TEXT    NOT NULL,           -- JSON-Liste der Firmware-Versionen
  PRIMARY KEY (day, install)
);
CREATE INDEX IF NOT EXISTS pings_install ON pings (install);
"""

UPSERT = """INSERT INTO pings (day, install, app, platform, chains, fw) VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT (day, install) DO UPDATE SET app = excluded.app, platform = excluded.platform,
  chains = excluded.chains, fw = excluded.fw"""

QUERIES = {
    "installs_all_time": ("one", "SELECT COUNT(DISTINCT install) FROM pings"),
    "active_30_days": ("one", "SELECT COUNT(*), COALESCE(SUM(c), 0) FROM "
                              "(SELECT MAX(chains) AS c FROM pings WHERE %s GROUP BY install)" % LAST30),
    "daily": ("all", "SELECT day, COUNT(*) AS installs, SUM(chains) AS chains FROM pings "
                     "WHERE %s GROUP BY day ORDER BY day" % LAST30),
    "monthly": ("all", "SELECT substr(day, 1, 7) AS month, COUNT(DISTINCT install) AS installs "
                       "FROM pings GROUP BY month ORDER BY month"),
    "app_versions": ("all", "SELECT app, COUNT(DISTINCT install) AS installs FROM pings "
                            "WHERE %s GROUP BY app ORDER BY installs DESC" % LAST30),
    "platforms": ("all", "SELECT platform, COUNT(DISTINCT install) AS installs FROM pings "
                         "WHERE %s GROUP BY platform ORDER BY installs DESC" % LAST30),
    "firmware_versions": ("all", "SELECT j.value AS fw, COUNT(DISTINCT install) AS installs "
                                 "FROM pings, json_each(pings.fw) AS j WHERE %s "
                                 "GROUP BY j.value ORDER BY installs DESC" % LAST30),
}


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()

    def ping(self, p):
        day = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        fw = json.dumps(sorted(set(p["fw"])))
        with self.lock:
            self.db.execute(UPSERT, (day, p["id"], p["app"], p["platform"], p["chains"], fw))

    def stats(self):
        out = {}
        with self.lock:
            for key, (kind, sql) in QUERIES.items():
                if kind == "one":
                    row = self.db.execute(sql).fetchone()
                    out[key] = row[0] if len(row) == 1 else {"installs": row[0], "chains": row[1]}
                else:
                    out[key] = [dict(r) for r in self.db.execute(sql).fetchall()]
        return out

    def cleanup(self):
        with self.lock:
            n = self.db.execute("DELETE FROM pings WHERE day < date('now', ?)", ("-%d days" % KEEP_DAYS,)).rowcount
        return n


def validate(p):
    """Gibt den Fehlertext zurück oder None."""
    if not isinstance(p, dict):
        return "invalid json"
    if not isinstance(p.get("id"), str) or not ID.match(p["id"]):
        return "id"
    if not isinstance(p.get("app"), str) or not VERSION.match(p["app"]):
        return "app"
    if p.get("platform") not in PLATFORMS:
        return "platform"
    c = p.get("chains")
    if not isinstance(c, int) or isinstance(c, bool) or not 0 <= c <= 200:
        return "chains"
    fw = p.setdefault("fw", [])
    if not isinstance(fw, list) or len(fw) > 20 or not all(isinstance(v, str) and VERSION.match(v) for v in fw):
        return "fw"
    return None


def make_handler(store, token):
    class Handler(BaseHTTPRequestHandler):
        server_version = "lk-telemetry"
        sys_version = ""

        def log_message(self, fmt, *args):  # keine Zugriffsprotokolle (enthielten IP-Adressen)
            pass

        def reply(self, status, data=None):
            body = b"" if data is None else json.dumps(data, indent=2).encode()
            self.send_response(status)
            if data is not None:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path != "/v1/ping":
                return self.reply(404, {"error": "not found"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 < n <= MAX_BODY:
                return self.reply(400, {"error": "too large" if n > MAX_BODY else "empty"})
            try:
                p = json.loads(self.rfile.read(n))
            except ValueError:
                return self.reply(400, {"error": "invalid json"})
            err = validate(p)
            if err:
                return self.reply(400, {"error": err})
            store.ping(p)
            self.reply(204)

        def do_GET(self):
            if self.path != "/v1/stats":
                return self.reply(404, {"error": "not found"})
            got = (self.headers.get("Authorization") or "").split(" ", 1)[-1].strip()
            if not hmac.compare_digest(got.encode(), token.encode()):
                return self.reply(401, {"error": "unauthorized"})
            self.reply(200, store.stats())

    return Handler


def cleanup_loop(store):
    while True:
        try:
            n = store.cleanup()
            if n:
                print("alte Einträge gelöscht:", n, flush=True)
        except sqlite3.Error as e:
            print("Aufräumen fehlgeschlagen:", e, file=sys.stderr, flush=True)
        time.sleep(24 * 3600)


def main():
    token = os.environ.get("LK_STATS_TOKEN", "")
    if len(token) < 16:
        sys.exit("LK_STATS_TOKEN setzen (mind. 16 Zeichen), z. B.: openssl rand -hex 24")
    host, _, port = os.environ.get("LK_LISTEN", "127.0.0.1:8787").rpartition(":")
    store = Store(os.environ.get("LK_DB", "telemetry.db"))
    threading.Thread(target=cleanup_loop, args=(store,), daemon=True).start()
    srv = ThreadingHTTPServer((host or "127.0.0.1", int(port)), make_handler(store, token))
    print("Statistik-Server auf %s:%s" % (host, port), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
