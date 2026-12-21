"""Auftrags-Wächter: meldet jeden NEUEN offenen Studio-Auftrag als eine Zeile.

Gedacht für den Monitor von Claude Code: jede Ausgabezeile = ein neuer Auftrag,
den das KI-Team erledigen soll. Läuft endlos, bis er beendet wird.
"""
import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8765"
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

seen = set()
first = True
while True:
    try:
        with urllib.request.urlopen(BASE + "/api/tasks/open", timeout=10) as r:
            tasks = json.loads(r.read().decode("utf-8"))
        for t in tasks:
            if t["id"] in seen:
                continue
            seen.add(t["id"])
            if not first or "--alle" in sys.argv:
                print(f"NEUER AUFTRAG projekt={t['project']} id={t['id']} abteilung={t['dept']} "
                      f"agent={t['agent']} text={t['text']!r}", flush=True)
        first = False
    except Exception as exc:  # Server kurz weg – weiter versuchen
        print(f"WAECHTER-FEHLER {exc}", flush=True) if "--debug" in sys.argv else None
    time.sleep(15)
