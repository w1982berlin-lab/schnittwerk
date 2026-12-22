"""SchnittWerk Studio – Abteilungen, Aufträge und Live-Verlauf.

Mensch und KI arbeiten am selben Studio-Dokument. Jede Änderung erhöht die
Versionsnummer und erscheint im Live-Verlauf, damit die Oberfläche sofort
anzeigen kann, was das KI-Team gerade tut.

Gespeichert wird getrennt vom Schnitt-Projekt: projects/<id>.studio.json
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from .fsutil import replace_retry

ROOT = Path(__file__).resolve().parent.parent
PROJECT_DIR = ROOT / "projects"

router = APIRouter(prefix="/api")
_lock = threading.RLock()

# Reihenfolge = Spielkarte. "section" = Datenbereich im Studio-Dokument.
DEPARTMENTS = [
    {"id": "idee",        "chapter": 1, "name": "Idee",            "icon": "💡", "agent": "Produzentin"},
    {"id": "drehbuch",    "chapter": 1, "name": "Drehbuch",        "icon": "✍️", "agent": "Autor"},
    {"id": "figuren",     "chapter": 1, "name": "Figuren",         "icon": "🎭", "agent": "Casting"},
    {"id": "orte",        "chapter": 1, "name": "Orte",            "icon": "🏰", "agent": "Szenenbild"},
    {"id": "look",        "chapter": 1, "name": "Look",            "icon": "🎨", "agent": "Art-Direktorin"},
    {"id": "storyboard",  "chapter": 2, "name": "Storyboard",      "icon": "🎬", "agent": "Kamera"},
    {"id": "bilder",      "chapter": 3, "name": "Bilder",          "icon": "🖼️", "agent": "Bildmaler"},
    {"id": "animation",   "chapter": 3, "name": "Animation",       "icon": "🎞️", "agent": "Animator"},
    {"id": "stimmen",     "chapter": 3, "name": "Stimmen",         "icon": "🎙️", "agent": "Sprecher-Regie"},
    {"id": "musik",       "chapter": 3, "name": "Musik & Geräusche", "icon": "🎵", "agent": "Komponist"},
    {"id": "schnitt",     "chapter": 4, "name": "Schnitt",         "icon": "✂️", "agent": "Cutterin"},
    {"id": "untertitel",  "chapter": 4, "name": "Untertitel",      "icon": "🌍", "agent": "Übersetzer"},
    {"id": "qualitaet",   "chapter": 4, "name": "Qualität",        "icon": "✅", "agent": "Prüfer"},
    {"id": "veroeffentlichen", "chapter": 4, "name": "Veröffentlichen", "icon": "🚀", "agent": "Produzentin"},
]
DEPT_IDS = [d["id"] for d in DEPARTMENTS]
STATUSES = ["offen", "arbeit", "pruefen", "fertig"]

# Datenbereiche, die per API gelesen/geschrieben werden dürfen
SECTIONS = {
    "idee": dict, "drehbuch": dict, "figuren": list, "orte": list, "look": dict,
    "storyboard": list, "bilder": dict, "animation": dict, "stimmen": dict,
    "musik": dict, "schnitt": dict, "untertitel": dict, "veroeffentlichen": dict,
}


def _empty_studio() -> dict:
    now = time.time()
    return {
        "version": 1,
        "updated": now,
        "depts": {d: {"status": "offen", "by": "", "updated": now} for d in DEPT_IDS},
        "idee": {
            "titel": "", "idee": "", "genre": "", "laenge_sek": 90, "zielgruppe": "",
            "sprachen": ["de"], "format": "16:9", "stimmung": "", "regeln": "",
        },
        "drehbuch": {"logline": "", "zusammenfassung": "", "szenen": []},
        "figuren": [],
        "orte": [],
        "look": {"stil": "", "farben": [], "kamera": "", "licht": "", "prompt_vorsatz": "", "verboten": ""},
        "storyboard": [],
        "bilder": {}, "animation": {}, "stimmen": {}, "musik": {},
        "schnitt": {}, "untertitel": {}, "veroeffentlichen": {},
        "pruefungen": [],
        "aufgaben": [],
        "verlauf": [],
    }


# ---------------------------------------------------------------- Speicher

def _path(pid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{10}", pid):
        raise HTTPException(400, "Ungültige Projekt-ID")
    if not (PROJECT_DIR / f"{pid}.json").exists():
        raise HTTPException(404, "Projekt nicht gefunden")
    return PROJECT_DIR / f"{pid}.studio.json"


def load(pid: str) -> dict:
    path = _path(pid)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        data = _empty_studio()
    # fehlende Felder bei älteren Dateien ergänzen
    base = _empty_studio()
    for k, v in base.items():
        data.setdefault(k, v)
    for d in DEPT_IDS:
        data["depts"].setdefault(d, base["depts"][d])
    return data


def _save(pid: str, data: dict) -> None:
    path = _path(pid)
    data["version"] = int(data.get("version", 0)) + 1
    data["updated"] = time.time()
    data["verlauf"] = data["verlauf"][-300:]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    replace_retry(tmp, path)


def _log(data: dict, by: str, dept: str, text: str) -> None:
    data["verlauf"].append({"t": time.time(), "by": by or "Mensch", "dept": dept, "text": text})


def _set_status(data: dict, dept: str, status: str, by: str) -> None:
    data["depts"][dept] = {"status": status, "by": by, "updated": time.time()}


# ---------------------------------------------------------------- API

@router.get("/studio/departments")
def departments():
    return {"departments": DEPARTMENTS, "statuses": STATUSES}


@router.get("/projects/{pid}/studio")
def get_studio(pid: str):
    with _lock:
        return load(pid)


@router.get("/projects/{pid}/studio/version")
def get_version(pid: str):
    with _lock:
        data = load(pid)
    return {"version": data["version"], "updated": data["updated"]}


class SectionUpdate(BaseModel):
    data: Any
    by: str = "Mensch"
    note: str = ""          # kurze Beschreibung für den Live-Verlauf
    status: str | None = None


@router.put("/projects/{pid}/studio/{section}")
def put_section(pid: str, section: str, req: SectionUpdate):
    if section not in SECTIONS:
        raise HTTPException(400, f"Unbekannter Bereich: {section}")
    if not isinstance(req.data, SECTIONS[section]):
        raise HTTPException(400, f"Bereich {section} erwartet {SECTIONS[section].__name__}")
    if req.status and req.status not in STATUSES:
        raise HTTPException(400, f"Status muss einer von {STATUSES} sein")
    with _lock:
        data = load(pid)
        if section == "stimmen":            # Aufnahmen (zeilen) verwaltet nur der Server – nie mit alter Kopie überschreiben
            req.data = {**req.data, "zeilen": data.get("stimmen", {}).get("zeilen", {})}
        if data.get(section) != req.data:
            _remember(pid, section, data.get(section), req.by)
        data[section] = req.data
        is_human = req.by.lower() in ("mensch", "du", "")
        if req.status:
            _set_status(data, section, req.status, req.by)
        elif data["depts"][section]["status"] == "offen":
            _set_status(data, section, "pruefen" if not is_human else "arbeit", req.by)
        if req.note or not is_human:
            _log(data, req.by, section, req.note or "hat Änderungen gespeichert")
        _save(pid, data)
        return {"ok": True, "version": data["version"]}


# ---------------------------------------------------------------- Zeitmaschine (frühere Versionen je Bereich)
HISTORY_KEEP = 15
BURST_SEC = 90          # wer am Stück weitertippt, erzeugt keine neuen Versionen (sonst wäre die KI-Fassung schnell weg)


def _history_path(pid: str) -> Path:
    return _path(pid).with_suffix(".verlauf")          # <id>.studio.verlauf – bewusst kein .json (Projektliste!)


def _read_history(pid: str) -> dict:
    try:
        return json.loads(_history_path(pid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember(pid: str, section: str, old, new_by: str, force: bool = False) -> None:
    """Alten Stand merken, bevor new_by ihn überschreibt (neueste zuerst).
    „by“ eines Eintrags = wer DIESEN Stand geschrieben hat. Schreibt dieselbe Person innerhalb von BURST_SEC
    weiter, wird nichts Neues gemerkt – der Stand vor ihrer Tipp-Serie bleibt erhalten."""
    now = time.time()
    hist = _read_history(pid)
    last = hist.setdefault("_zuletzt", {}).get(section) or {}
    hist["_zuletzt"][section] = {"by": new_by, "t": now}
    burst = last.get("by") == new_by and now - float(last.get("t") or 0) < BURST_SEC
    empty = old in (None, "", [], {}) or old == _empty_studio().get(section)   # Anfangszustand ist keine Version
    if (force or not burst) and not empty:
        hist[section] = ([{"t": now, "by": last.get("by", ""), "data": old}] + hist.get(section, []))[:HISTORY_KEEP]
    path = _history_path(pid)
    tmp = path.with_suffix(".verlauf.tmp")
    tmp.write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")
    replace_retry(tmp, path)


def _summary(section: str, value) -> str:
    if isinstance(value, list):
        return f"{len(value)} Einträge"
    if isinstance(value, dict):
        if section == "drehbuch":
            return f"{len(value.get('szenen', []))} Szenen"
        if section == "idee":
            return (value.get("titel") or value.get("idee") or "")[:40]
        return f"{len([k for k, v in value.items() if v not in (None, '', [], {})])} Felder"
    return str(value)[:40]


@router.get("/projects/{pid}/studio/{section}/verlauf")
def section_history(pid: str, section: str):
    if section not in SECTIONS:
        raise HTTPException(400, f"Unbekannter Bereich: {section}")
    with _lock:
        entries = _read_history(pid).get(section, [])
    return [{"index": i, "t": e["t"], "by": e.get("by", ""), "info": _summary(section, e["data"])}
            for i, e in enumerate(entries)]


class RestoreRequest(BaseModel):
    index: int = -1
    t: float | None = None   # Zeitstempel des Eintrags – sicherer als die Position (Liste kann sich verschieben)
    by: str = "Mensch"


@router.post("/projects/{pid}/studio/{section}/zurueck")
def restore_section(pid: str, section: str, req: RestoreRequest):
    """Frühere Version zurückholen. Der aktuelle Stand wandert selbst in die Zeitmaschine → rückgängig machbar."""
    if section not in SECTIONS:
        raise HTTPException(400, f"Unbekannter Bereich: {section}")
    with _lock:
        entries = _read_history(pid).get(section, [])
        if req.t is not None:
            hit = next((e for e in entries if abs(float(e["t"]) - req.t) < 1e-6), None)
        else:
            hit = entries[req.index] if 0 <= req.index < len(entries) else None
        if not hit:
            raise HTTPException(404, "Diese Version gibt es nicht (mehr).")
        old = hit["data"]
        data = load(pid)
        if section == "stimmen":                       # Aufnahmen bleiben – nur Besetzung & Co. zurück
            old = {**old, "zeilen": data.get("stimmen", {}).get("zeilen", {})}
        _remember(pid, section, data.get(section), req.by, force=True)   # Zurückholen immer umkehrbar
        data[section] = old
        _set_status(data, section, "pruefen", req.by)
        _log(data, req.by, section, f"frühere Version zurückgeholt ⏪ ({_summary(section, old)})")
        _save(pid, data)
        return {"ok": True, "version": data["version"]}


class StatusUpdate(BaseModel):
    status: str
    by: str = "Mensch"
    note: str = ""


@router.post("/projects/{pid}/studio/{dept}/status")
def set_status(pid: str, dept: str, req: StatusUpdate):
    if dept not in DEPT_IDS:
        raise HTTPException(400, f"Unbekannte Abteilung: {dept}")
    if req.status not in STATUSES:
        raise HTTPException(400, f"Status muss einer von {STATUSES} sein")
    texts = {"fertig": "hat freigegeben ✅", "pruefen": "bittet um Prüfung 👀",
             "arbeit": "arbeitet daran ⚙️", "offen": "hat zurückgesetzt"}
    with _lock:
        data = load(pid)
        _set_status(data, dept, req.status, req.by)
        _log(data, req.by, dept, req.note or texts[req.status])
        _save(pid, data)
        return {"ok": True, "version": data["version"]}


class Review(BaseModel):
    dept: str
    by: str = "Prüfer"
    score: int = 0           # 1–10
    notes: str = ""
    passed: bool = False


@router.post("/projects/{pid}/studio/review")
def add_review(pid: str, req: Review):
    if req.dept not in DEPT_IDS:
        raise HTTPException(400, f"Unbekannte Abteilung: {req.dept}")
    with _lock:
        data = load(pid)
        data["pruefungen"].append({"id": uuid.uuid4().hex[:8], "t": time.time(), **req.model_dump()})
        _log(data, req.by, req.dept, f"Prüfung: {req.score}/10 {'✅ bestanden' if req.passed else '🔁 nachbessern'}")
        _save(pid, data)
        return {"ok": True, "version": data["version"]}


class LogEntry(BaseModel):
    by: str
    dept: str = ""
    text: str


@router.post("/projects/{pid}/studio/log")
def add_log(pid: str, req: LogEntry):
    """Agenten melden hier, woran sie gerade arbeiten (erscheint live)."""
    with _lock:
        data = load(pid)
        _log(data, req.by, req.dept, req.text)
        _save(pid, data)
        return {"ok": True, "version": data["version"]}


# ---------------------------------------------------------------- Aufträge

class NewTask(BaseModel):
    dept: str
    text: str = ""
    by: str = "Mensch"


@router.post("/projects/{pid}/tasks")
def create_task(pid: str, req: NewTask):
    if req.dept not in DEPT_IDS:
        raise HTTPException(400, f"Unbekannte Abteilung: {req.dept}")
    dept = next(d for d in DEPARTMENTS if d["id"] == req.dept)
    task = {
        "id": uuid.uuid4().hex[:8], "dept": req.dept, "text": req.text.strip(),
        "by": req.by, "agent": dept["agent"], "status": "offen",
        "result": "", "created": time.time(), "updated": time.time(),
    }
    with _lock:
        data = load(pid)
        task["vorher"] = data["depts"][req.dept]["status"]    # zum Zurücksetzen, falls abgebrochen wird
        data["aufgaben"].append(task)
        _set_status(data, req.dept, "arbeit", dept["agent"])
        _log(data, req.by, req.dept, f"Auftrag an {dept['agent']}: {task['text'] or dept['name'] + ' erstellen'}")
        _save(pid, data)
    return task


TEAM_DEPTS = ["idee", "drehbuch", "figuren", "orte", "look", "storyboard", "stimmen", "musik", "untertitel"]


class TeamTask(BaseModel):
    text: str = ""
    sprachen: list[str] = []
    laenge_sek: int | None = None
    by: str = "Mensch"


@router.post("/projects/{pid}/tasks/team")
def create_team_tasks(pid: str, req: TeamTask):
    """„Ganzes Team, los!“: jede noch nicht fertige Planungs-Station bekommt einen Auftrag (in Film-Reihenfolge).
    Bei einem neuen Film landen Wunsch, Sprachen und Länge gleich in der Idee."""
    wish = req.text.strip()[:600]
    langs = [x for x in dict.fromkeys(req.sprachen) if x in ("de", "en", "fa")]
    if req.laenge_sek is not None and req.laenge_sek not in (30, 60, 90, 120, 180):
        raise HTTPException(400, "Länge: 30, 60, 90, 120 oder 180 Sekunden")
    group = uuid.uuid4().hex[:6]
    created = []
    with _lock:
        data = load(pid)
        idee = data.get("idee") or {}
        if not (idee.get("titel") or "").strip():          # neuer Film → Wünsche direkt in die Idee
            if wish and not (idee.get("idee") or "").strip():
                idee["idee"] = wish
            if langs:
                idee["sprachen"] = langs
            if req.laenge_sek:
                idee["laenge_sek"] = req.laenge_sek
            data["idee"] = idee
        busy = {t["dept"] for t in data["aufgaben"] if t["status"] in ("offen", "arbeit")}
        extra = " · ".join(x for x in (f"Sprachen: {', '.join(langs)}" if langs else "",
                                        f"Länge: {req.laenge_sek} s" if req.laenge_sek else "") if x)
        for i, dept_id in enumerate(TEAM_DEPTS, 1):
            if data["depts"][dept_id]["status"] in ("fertig", "pruefen") or dept_id in busy:   # erledigt / wartet auf Blick
                continue
            dept = next(d for d in DEPARTMENTS if d["id"] == dept_id)
            text = f"Ganzes Team ({i}/{len(TEAM_DEPTS)}): " + (wish or "Mach den Film fertig!") + (f" · {extra}" if extra else "")
            task = {"id": uuid.uuid4().hex[:8], "dept": dept_id, "text": text, "by": req.by, "agent": dept["agent"],
                    "status": "offen", "result": "", "gruppe": group, "created": time.time() + i * 0.001,
                    "updated": time.time()}
            data["aufgaben"].append(task)            # Station leuchtet erst, wenn ihr Agent den Auftrag übernimmt
            created.append(task)
        if not created:
            raise HTTPException(400, "Alle Stationen sind schon fertig, in Arbeit oder warten auf deinen Blick 🎉")
        _log(data, req.by, "idee", f"🤖 Ganzes Team, los! {len(created)} Aufträge" + (f": „{wish[:80]}“" if wish else ""))
        _save(pid, data)
    return {"gruppe": group, "auftraege": created}


class TaskUpdate(BaseModel):
    status: str
    result: str = ""
    by: str = ""


@router.patch("/projects/{pid}/tasks/{tid}")
def update_task(pid: str, tid: str, req: TaskUpdate):
    if req.status not in ("offen", "arbeit", "fertig", "abgebrochen"):
        raise HTTPException(400, "Status: offen | arbeit | fertig | abgebrochen")
    with _lock:
        data = load(pid)
        task = next((t for t in data["aufgaben"] if t["id"] == tid), None)
        if not task:
            raise HTTPException(404, "Auftrag nicht gefunden")
        before = task["status"]
        task.update(status=req.status, result=req.result or task["result"], updated=time.time())
        who = req.by or task["agent"]
        station = data["depts"][task["dept"]]
        if req.status == "fertig":
            if data["depts"][task["dept"]]["status"] != "fertig":
                _set_status(data, task["dept"], "pruefen", who)
            _log(data, who, task["dept"], "Auftrag erledigt – bitte prüfen 👀" + (f" ({req.result})" if req.result else ""))
        elif req.status == "arbeit":
            if before == "offen" and station["status"] != "fertig":   # nur echtes Übernehmen lässt die Station leuchten
                task.setdefault("vorher", station["status"])
                _set_status(data, task["dept"], "arbeit", who)
            _log(data, who, task["dept"], "hat den Auftrag übernommen ⚙️")
        elif req.status == "abgebrochen":
            others = any(t is not task and t["dept"] == task["dept"] and t["status"] in ("offen", "arbeit")
                         for t in data["aufgaben"])
            if before in ("offen", "arbeit") and "vorher" in task and station["status"] == "arbeit" and not others:
                _set_status(data, task["dept"], task["vorher"], who)          # Station wieder wie vorher
            _log(data, who, task["dept"], "Auftrag abgebrochen")
        _save(pid, data)
        return task


@router.get("/tasks/open")
def open_tasks():
    """Alle offenen Aufträge aller Projekte – hier holt sich das KI-Team Arbeit."""
    out = []
    with _lock:
        for p in PROJECT_DIR.glob("*.studio.json"):
            pid = p.name.split(".")[0]
            try:
                data = load(pid)
            except HTTPException:
                continue
            for t in data["aufgaben"]:
                if t["status"] == "offen":
                    out.append({"project": pid, **t})
    return sorted(out, key=lambda t: t["created"])
