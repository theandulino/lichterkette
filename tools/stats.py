#!/usr/bin/env python3
"""Nutzungszahlen: Downloads der GitHub-Releases und (optional) die anonyme App-Statistik.

  python tools/stats.py                                   # Downloads pro Release und Datei
  python tools/stats.py --telemetry https://lichterkette.infinisync.at # zusätzlich aktive Installationen

Öffentliches Repo: kein Token nötig. Privates Repo: Umgebungsvariable GITHUB_TOKEN mit
einem eigenen Token (nur Leserecht "Contents") setzen.
Für --telemetry: Umgebungsvariable LK_STATS_TOKEN = Passwort aus /etc/lichterkette-telemetry.env auf dem Server.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

UA = "lichterkette-stats"


def get(url, token=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def downloads(repo):
    token = os.environ.get("GITHUB_TOKEN")
    releases, page = [], 1
    while True:
        try:
            batch = get("https://api.github.com/repos/%s/releases?per_page=100&page=%d" % (repo, page), token)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                sys.exit("Repo %s nicht gefunden. Privat? Dann GITHUB_TOKEN setzen oder Repo öffentlich machen." % repo)
            raise
        releases += batch
        if len(batch) < 100:
            break
        page += 1

    print("Downloads (GitHub-Releases, %s)" % repo)
    total = {"apk": 0, "bin": 0}
    for rel in releases:
        assets = rel.get("assets", [])
        n = sum(a["download_count"] for a in assets)
        print("\n  %-10s %s  %5d Downloads" % (rel["tag_name"], (rel.get("published_at") or "")[:10], n))
        for a in sorted(assets, key=lambda a: -a["download_count"]):
            print("    %-40s %5d" % (a["name"], a["download_count"]))
            ext = a["name"].rsplit(".", 1)[-1]
            if ext in total:
                total[ext] += a["download_count"]
    if not releases:
        print("  noch keine Releases")
    print("\n  Summe: %d App-Downloads (APK), %d Firmware-Downloads (.bin)" % (total["apk"], total["bin"]))


def telemetry(url):
    token = os.environ.get("LK_STATS_TOKEN")
    if not token:
        sys.exit("LK_STATS_TOKEN setzen (Passwort aus /etc/lichterkette-telemetry.env)")
    s = get(url.rstrip("/") + "/v1/stats", token)
    a = s["active_30_days"]
    print("\nApp-Statistik (opt-in, %s)" % url)
    print("  Aktiv in den letzten 30 Tagen: %d Installationen mit zusammen %d Ketten" % (a["installs"], a["chains"]))
    print("  Seit Beginn: %d Installationen" % s["installs_all_time"])
    if s["monthly"]:
        print("\n  Pro Monat:  " + "  ".join("%s: %d" % (m["month"], m["installs"]) for m in s["monthly"]))
    if s["daily"]:
        print("  Letzte Tage: " + "  ".join("%s: %d" % (d["day"][5:], d["installs"]) for d in s["daily"][-7:]))
    for title, key, field in (("App-Versionen", "app_versions", "app"), ("Plattformen", "platforms", "platform"),
                              ("Firmware-Versionen", "firmware_versions", "fw")):
        if s[key]:
            print("  %-19s " % (title + ":") + ", ".join("%s %d" % (r[field], r["installs"]) for r in s[key]))


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default="theandulino/lichterkette")
    ap.add_argument("--telemetry", metavar="URL", help="URL des Statistik-Servers, z. B. https://lichterkette.infinisync.at")
    ap.add_argument("--no-downloads", action="store_true")
    a = ap.parse_args()
    if not a.no_downloads:
        downloads(a.repo)
    if a.telemetry:
        telemetry(a.telemetry)


if __name__ == "__main__":
    main()
