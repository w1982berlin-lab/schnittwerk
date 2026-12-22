"""SchnittWerk – Ein-Klick-Film: vom fertigen Drehbuch zum Video in einem Durchlauf.

Schritte: 🎭 Stimmen verteilen → 🎙️ Dialoge aufnehmen → ✂️ Rohschnitt → 🎞️ Video rendern.
Bereits Erledigtes wird wiederverwendet (Stimmen-Cache, Tafel-Cache, Export-Zwischenspeicher),
deshalb ist ein zweiter Durchlauf nach kleinen Änderungen schnell.

- POST /api/projects/{pid}/studio/ein-klick  {quality: vorschau|hd, by}
- GET  /api/projects/{pid}/studio/ein-klick  → Fortschritt
"""

from __future__ import annotations

import re
import threading
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import export, music, roughcut, studio, voices

router = APIRouter()
_jobs: dict[str, dict] = {}

STEPS = [
    {"id": "besetzung", "icon": "🎭", "name": "Stimmen verteilen"},
    {"id": "stimmen", "icon": "🎙️", "name": "Dialoge aufnehmen"},
    {"id": "rohschnitt", "icon": "✂️", "name": "Film schneiden"},
    {"id": "musik", "icon": "🎵", "name": "Musik komponieren"},
    {"id": "video", "icon": "🎞️", "name": "Video rendern"},
]
_RANK = {"high": 0, "medium": 1, "low": 2, "x_low": 3}
_FEM = re.compile(r"\b(sie|ihre|ihr|frau|mädchen|tochter|mutter|mama|oma|großmutter|schwester|tante|weiblich|dame|"
                  r"she|her|girl|woman|mother|grandmother|sister|aunt)\b")
_MAL = re.compile(r"\b(er|sein|seine|mann|junge|sohn|vater|papa|opa|großvater|bruder|onkel|männlich|herr|"
                  r"he|his|boy|man|father|grandfather|brother|uncle)\b")


def guess_gender(fig: dict) -> str:
    t = " ".join(str(fig.get(k) or "") for k in ("aussehen", "charakter", "stimme", "rolle", "bild_prompt")).lower()
    return "f" if len(_FEM.findall(t)) > len(_MAL.findall(t)) else "m"


def child_pitch(fig: dict) -> int:
    """Kinder (unter 13) bekommen eine höhere Stimme – Piper hat keine Kinderstimmen."""
    m = re.search(r"\d+", str(fig.get("alter") or ""))
    return 4 if m and int(m.group()) < 13 else 0


def auto_cast(figuren: list[dict], cast: dict, voice_list: list[dict]) -> int:
    """Figuren ohne Stimme bekommen eine passende (Sprache, Geschlecht, beste Qualität, möglichst verschieden).
    Vorhandene Besetzung bleibt unangetastet. Gibt Anzahl neu besetzter Figuren zurück."""
    used = {c.get("voice", "").split(":")[0] for c in cast.values() if c.get("voice")}
    added = 0
    for f in figuren:
        if cast.get(f["id"], {}).get("voice"):
            continue
        lang = f.get("stimme_sprache") or "de"
        g = guess_gender(f)
        pool = sorted((v for v in voice_list if v["language"] == lang and v.get("gender") == g and not v.get("note")),
                      key=lambda v: _RANK.get(v.get("quality"), 9))
        pick = next((v for v in pool if v["id"] not in used), pool[0] if pool else None) \
            or next((v for v in voice_list if v["language"] == lang), None)
        if not pick:
            continue
        used.add(pick["id"])
        entry = {**cast.get(f["id"], {}), "voice": f"{pick['id']}:neutral" if pick.get("speakers") else pick["id"],
                 "speed": cast.get(f["id"], {}).get("speed") or 1}
        if child_pitch(f) and "pitch" not in entry:
            entry["pitch"] = child_pitch(f)
        for other in ("de", "en", "fa"):                 # Ersatzstimme für Zeilen in anderer Sprache
            if other != lang and not entry.get(f"voice_{other}"):
                alt = sorted((v for v in voice_list if v["language"] == other and v.get("gender") == g and not v.get("note")),
                             key=lambda v: _RANK.get(v.get("quality"), 9))
                if alt:
                    entry[f"voice_{other}"] = alt[0]["id"]
        cast[f["id"]] = entry
        added += 1
    return added


class OneClickRequest(BaseModel):
    quality: str = "vorschau"
    by: str = "Produzentin"


@router.post("/api/projects/{pid}/studio/ein-klick")
def start(pid: str, req: OneClickRequest):
    from . import app as appmod
    job = _jobs.get(pid)
    if job and job["running"]:
        return job
    if req.quality not in export.QUALITY:
        raise HTTPException(400, "Qualität muss vorschau oder hd sein.")
    appmod.get_project(pid)                               # 404, falls es das Projekt nicht gibt
    with studio._lock:
        data = studio.load(pid)
    if not data["drehbuch"].get("szenen"):
        raise HTTPException(400, "Zuerst braucht es ein Drehbuch mit Szenen.")
    job = {"running": True, "step": None, "steps": [dict(s, state="wartet") for s in STEPS],
           "progress": 0.0, "error": None, "file": None, "started": time.time(), "quality": req.quality}
    _jobs[pid] = job
    threading.Thread(target=_worker, args=(pid, req, job), daemon=True).start()
    return job


@router.get("/api/projects/{pid}/studio/ein-klick")
def status(pid: str):
    return _jobs.get(pid, {"running": False, "step": None, "steps": [dict(s, state="wartet") for s in STEPS],
                           "progress": 0.0, "error": None, "file": None})


def _log(pid: str, by: str, dept: str, text: str) -> None:
    with studio._lock:
        d = studio.load(pid)
        studio._log(d, by, dept, text)
        studio._save(pid, d)


def _worker(pid: str, req: OneClickRequest, job: dict) -> None:
    weights = {"besetzung": 0.02, "stimmen": 0.26, "rohschnitt": 0.13, "musik": 0.07, "video": 0.52}
    base = 0.0

    def enter(step_id: str):
        job["step"] = step_id
        for s in job["steps"]:
            if s["id"] == step_id:
                s["state"] = "läuft"

    def leave(step_id: str, note: str = ""):
        nonlocal base
        for s in job["steps"]:
            if s["id"] == step_id:
                s["state"] = "fertig"
                s["note"] = note
        base += weights[step_id]
        job["progress"] = round(base, 3)

    try:
        _log(pid, "Produzentin", "veroeffentlichen", "🚀 Ein-Klick-Film gestartet: Stimmen → Schnitt → Video")
        # 1) Besetzung
        enter("besetzung")
        with studio._lock:
            data = studio.load(pid)
            st = data.setdefault("stimmen", {})
            cast = st.setdefault("besetzung", {})
            added = auto_cast(data.get("figuren", []), cast, voices._tts().list_voices())
            if added:
                studio._log(data, "Sprecher-Regie", "stimmen", f"{added} Figuren automatisch besetzt 🎭")
            studio._save(pid, data)
        leave("besetzung", f"{added} neu besetzt" if added else "Besetzung stand schon")

        # 2) Aufnahmen (bereits aufgenommene Zeilen kommen aus dem Zwischenspeicher)
        enter("stimmen")
        lines = [z for s in data["drehbuch"].get("szenen", []) for z in s.get("zeilen", [])
                 if z.get("figur_id") and voices._clean(z.get("text"))]
        if lines:
            while True:                                  # läuft schon eine Aufnahme? abwarten
                with voices._start_lock:
                    if not voices._render_jobs.get(pid, {}).get("running"):
                        vjob = {"running": True, "done": 0, "total": len(lines), "errors": []}
                        voices._render_jobs[pid] = vjob
                        break
                time.sleep(0.5)
            t = threading.Thread(target=voices._render_worker, args=(pid, "Sprecher-Regie", vjob), daemon=True)
            t.start()
            while t.is_alive():
                job["progress"] = round(base + weights["stimmen"] * vjob["done"] / max(1, vjob["total"]), 3)
                time.sleep(0.3)
            if vjob["errors"]:
                raise RuntimeError("Aufnahme: " + vjob["errors"][0])
        leave("stimmen", f"{len(lines)} Zeilen")

        # 3) Rohschnitt
        enter("rohschnitt")
        r = roughcut.rough_cut(pid, roughcut.RoughCutRequest(by="Cutterin"))
        leave("rohschnitt", f"{round(r['laenge'])} s, {r['einstellungen']} Einstellungen")

        # 4) Musik (eigene Musik bleibt; „keine Musik“ wird respektiert)
        enter("musik")
        with studio._lock:
            md = studio.load(pid).get("musik", {})
        if md.get("eigene"):
            leave("musik", "eigene Musik bleibt")
        else:
            res = music.compose(pid)
            leave("musik", "aus" if res.get("aus") else "komponiert")

        # 4) Video
        enter("video")
        while export._jobs.get(pid, {}).get("running"):   # läuft schon ein Export? erst fertig werden lassen
            time.sleep(0.5)
        ej = export.start_export(pid, export.ExportRequest(quality=req.quality, by="Produzentin"))
        while True:
            ej = export._jobs.get(pid, ej)
            job["progress"] = round(base + weights["video"] * float(ej.get("progress") or 0), 3)
            if not ej["running"]:
                break
            time.sleep(0.4)
        if ej.get("error"):
            raise RuntimeError("Video: " + ej["error"])
        job["file"] = ej["file"]
        leave("video", ej["file"].rsplit("/", 1)[-1])
        try:                                           # Titelbild gleich mitmachen (≈1 s) – Fehler hier stoppen den Film nicht
            from .poster import make_poster, PosterRequest
            job["titelbild"] = make_poster(pid, PosterRequest(by="Art-Direktorin"))["url"]
        except Exception:
            pass
        try:                                           # Film-Check gleich hinterher (≈ 3 s): passt Ton, Bild, Länge?
            from .filmcheck import run_check, CheckRequest
            fc = run_check(pid, CheckRequest(by="Prüfer"))
            job["filmcheck"] = {"ok": fc["ok"], "gut": sum(p["ok"] for p in fc["punkte"]), "von": len(fc["punkte"])}
        except Exception:
            pass
        job["progress"] = 1.0
        job["seconds"] = round(time.time() - job["started"], 1)
        _log(pid, "Produzentin", "veroeffentlichen", f"🎉 Ein-Klick-Film fertig in {job['seconds']} s!")
    except Exception as exc:
        msg = getattr(exc, "detail", None) or str(exc)
        job["error"] = str(msg)[:400]
        for s in job["steps"]:
            if s["state"] == "läuft":
                s["state"] = "fehler"
        _log(pid, "Produzentin", "veroeffentlichen", f"Ein-Klick-Film gestoppt: {job['error']}")
    finally:
        job["running"] = False
