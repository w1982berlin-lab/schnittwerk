"""SchnittWerk Studio – Kommandozeile für KI-Agenten.

Beispiele (Server muss laufen, Standard http://127.0.0.1:8765):

  python tools/studio_cli.py projekte
  python tools/studio_cli.py lesen   <projekt> [bereich]
  python tools/studio_cli.py schreiben <projekt> <bereich> <datei.json> --von Autor --notiz "Szene 1–4 geschrieben" [--status pruefen]
  python tools/studio_cli.py status  <projekt> <abteilung> <offen|arbeit|pruefen|fertig> --von Prüfer [--notiz "..."]
  python tools/studio_cli.py melden  <projekt> <abteilung> "Text für den Live-Verlauf" --von Autor
  python tools/studio_cli.py pruefung <projekt> <abteilung> <punkte 1-10> "Notizen" --von Prüfer [--bestanden]
  python tools/studio_cli.py auftraege
  python tools/studio_cli.py auftrag <projekt> <auftrag-id> <arbeit|fertig|abgebrochen> --von Autor [--ergebnis "..."]
  python tools/studio_cli.py neu-auftrag <projekt> <abteilung> "Wunsch" --von Regisseur

Bereiche: idee, drehbuch, figuren, orte, look, storyboard, bilder, animation,
stimmen, musik, schnitt, untertitel, veroeffentlichen
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("SCHNITTWERK_URL", "http://127.0.0.1:8765")

# Windows-Konsole: Umlaute/Farsi korrekt ausgeben
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def call(method: str, path: str, body=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")
        sys.exit(f"FEHLER {e.code}: {msg}")
    except urllib.error.URLError as e:
        sys.exit(f"FEHLER: Server nicht erreichbar ({e.reason}). Läuft SchnittWerk?")


def out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description="SchnittWerk Studio CLI für KI-Agenten")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("projekte")

    p = sub.add_parser("lesen"); p.add_argument("projekt"); p.add_argument("bereich", nargs="?")

    p = sub.add_parser("schreiben")
    p.add_argument("projekt"); p.add_argument("bereich"); p.add_argument("datei")
    p.add_argument("--von", default="KI"); p.add_argument("--notiz", default=""); p.add_argument("--status")

    p = sub.add_parser("status")
    p.add_argument("projekt"); p.add_argument("abteilung"); p.add_argument("wert")
    p.add_argument("--von", default="KI"); p.add_argument("--notiz", default="")

    p = sub.add_parser("melden")
    p.add_argument("projekt"); p.add_argument("abteilung"); p.add_argument("text"); p.add_argument("--von", default="KI")

    p = sub.add_parser("pruefung")
    p.add_argument("projekt"); p.add_argument("abteilung"); p.add_argument("punkte", type=int); p.add_argument("notizen")
    p.add_argument("--von", default="Prüfer"); p.add_argument("--bestanden", action="store_true")

    sub.add_parser("auftraege")

    p = sub.add_parser("auftrag")
    p.add_argument("projekt"); p.add_argument("id"); p.add_argument("wert")
    p.add_argument("--von", default=""); p.add_argument("--ergebnis", default="")

    p = sub.add_parser("neu-auftrag")
    p.add_argument("projekt"); p.add_argument("abteilung"); p.add_argument("text"); p.add_argument("--von", default="Regisseur")

    a = ap.parse_args()

    if a.cmd == "projekte":
        out(call("GET", "/api/projects"))
    elif a.cmd == "lesen":
        data = call("GET", f"/api/projects/{a.projekt}/studio")
        out(data.get(a.bereich) if a.bereich else data)
    elif a.cmd == "schreiben":
        with open(a.datei, encoding="utf-8") as f:
            payload = json.load(f)
        body = {"data": payload, "by": a.von, "note": a.notiz}
        if a.status:
            body["status"] = a.status
        out(call("PUT", f"/api/projects/{a.projekt}/studio/{a.bereich}", body))
    elif a.cmd == "status":
        out(call("POST", f"/api/projects/{a.projekt}/studio/{a.abteilung}/status",
                 {"status": a.wert, "by": a.von, "note": a.notiz}))
    elif a.cmd == "melden":
        out(call("POST", f"/api/projects/{a.projekt}/studio/log", {"by": a.von, "dept": a.abteilung, "text": a.text}))
    elif a.cmd == "pruefung":
        out(call("POST", f"/api/projects/{a.projekt}/studio/review",
                 {"dept": a.abteilung, "by": a.von, "score": a.punkte, "notes": a.notizen, "passed": a.bestanden}))
    elif a.cmd == "auftraege":
        out(call("GET", "/api/tasks/open"))
    elif a.cmd == "auftrag":
        out(call("PATCH", f"/api/projects/{a.projekt}/tasks/{a.id}",
                 {"status": a.wert, "by": a.von, "result": a.ergebnis}))
    elif a.cmd == "neu-auftrag":
        out(call("POST", f"/api/projects/{a.projekt}/tasks", {"dept": a.abteilung, "text": a.text, "by": a.von}))


if __name__ == "__main__":
    main()
