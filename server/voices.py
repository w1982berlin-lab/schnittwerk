"""SchnittWerk Studio – Abteilung Stimmen (Sprecher-Regie).

- Stimmen auflisten und probehören
- Figuren eine Stimme zuweisen (Besetzung)
- Alle Dialogzeilen des Drehbuchs vertonen (im Hintergrund, live im Verlauf)

Daten im Studio-Bereich ``stimmen``:
    besetzung: {figur_id: {voice, speed}}
    zeilen:    {zeilen_id: {url, duration, hash, voice}}
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import studio

ROOT = Path(__file__).resolve().parent.parent
TTS_CACHE = ROOT / "cache" / "tts"
TTS_CACHE.mkdir(parents=True, exist_ok=True)

router = APIRouter()
_render_jobs: dict[str, dict] = {}          # Projekt -> Fortschritt
_FARSI = re.compile(r"[\u0600-\u06FF]")

DEFAULT_VOICE = {"de": "de_DE-thorsten-high", "en": "en_US-ryan-high", "fa": "fa_IR-amir-medium"}
DEFAULT_VOICE_F = {"de": "de_DE-kerstin-medium", "en": "en_US-lessac-high", "fa": "fa_IR-magnoliasis-medium"}


def _tts():
    """Piper erst bei Bedarf laden (spart Startzeit)."""
    try:
        from . import tts
    except Exception as exc:  # pragma: no cover
        raise HTTPException(500, f"Sprachausgabe nicht verfügbar: {exc}")
    return tts


def _lang_of(text: str) -> str:
    return "fa" if _FARSI.search(text or "") else "de"


def _clean(text: str) -> str:
    # Regieanweisungen in Klammern nicht mitsprechen
    return re.sub(r"\s+", " ", re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text or "")).strip()


def _voice_for(cast: dict, figur: dict | None, text: str) -> tuple[str, float]:
    """Stimme für eine Zeile: Besetzung, passend zur Sprache des Textes."""
    tts = _tts()
    lang = _lang_of(text)
    info = cast.get(figur["id"], {}) if figur else {}
    voice = info.get("voice") or ""
    speed = float(info.get("speed") or 1.0)
    voices = {v["id"]: v for v in tts.list_voices()}
    base_id = voice.split(":")[0]
    # Schrift entscheidet: persische Schrift → Farsi-Stimme; lateinisch → eigene de/en-Stimme behalten
    if base_id in voices and (voices[base_id]["language"] == "fa") == (lang == "fa"):
        return voice, speed
    if lang == "de" and figur and figur.get("stimme_sprache") == "en":
        lang = "en"
    # Sprache passt nicht (z. B. Farsi-Zeile, deutsche Stimme): passende Ersatzstimme gleichen Geschlechts
    gender = voices.get(base_id, {}).get("gender", "m")
    alt = info.get(f"voice_{lang}")
    if alt:
        return alt, speed
    return (DEFAULT_VOICE_F if gender == "f" else DEFAULT_VOICE)[lang], speed


@router.get("/api/tts/voices")
def voices():
    return _tts().list_voices()


class Preview(BaseModel):
    voice: str
    text: str
    speed: float = 1.0


@router.post("/api/tts/preview")
def preview(req: Preview):
    text = _clean(req.text)[:400]
    if not text:
        raise HTTPException(400, "Kein Text")
    key = hashlib.sha1(f"{req.voice}|{req.speed}|{text}".encode()).hexdigest()[:16]
    out = TTS_CACHE / "preview" / f"{key}.mp3"
    out.parent.mkdir(exist_ok=True)
    if not out.exists():
        try:
            _tts().synthesize(text, req.voice, out, speed=req.speed)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    return {"url": f"/tts/preview/{out.name}"}


@router.get("/tts/{sub}/{name}")
def serve(sub: str, name: str):
    path = (TTS_CACHE / sub / name).resolve()
    if path.parent.parent != TTS_CACHE.resolve() or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


class RenderRequest(BaseModel):
    by: str = "Sprecher-Regie"


@router.post("/api/projects/{pid}/studio/stimmen/render")
def render(pid: str, req: RenderRequest):
    """Vertont alle Dialogzeilen im Hintergrund. Fortschritt erscheint im Live-Verlauf."""
    job = _render_jobs.get(pid)
    if job and job["running"]:
        return job
    with studio._lock:
        data = studio.load(pid)
    lines = [(s, z) for s in data["drehbuch"].get("szenen", []) for z in s.get("zeilen", [])
             if z.get("figur_id") and _clean(z.get("text"))]
    if not lines:
        raise HTTPException(400, "Im Drehbuch gibt es noch keine Dialogzeilen.")
    job = {"running": True, "done": 0, "total": len(lines), "errors": []}
    _render_jobs[pid] = job
    threading.Thread(target=_render_worker, args=(pid, req.by, job), daemon=True).start()
    return job


@router.get("/api/projects/{pid}/studio/stimmen/render")
def render_status(pid: str):
    return _render_jobs.get(pid, {"running": False, "done": 0, "total": 0, "errors": []})


def _render_worker(pid: str, by: str, job: dict) -> None:
    tts = _tts()
    outdir = TTS_CACHE / pid
    outdir.mkdir(exist_ok=True)
    try:
        with studio._lock:
            data = studio.load(pid)
            studio._set_status(data, "stimmen", "arbeit", by)
            studio._log(data, by, "stimmen", f"Starte Aufnahme: {job['total']} Zeilen 🎙️")
            studio._save(pid, data)
        figs = {f["id"]: f for f in data.get("figuren", [])}
        cast = data.get("stimmen", {}).get("besetzung", {})
        results = dict(data.get("stimmen", {}).get("zeilen", {}))
        lines = [z for s in data["drehbuch"].get("szenen", []) for z in s.get("zeilen", [])
                 if z.get("figur_id") and _clean(z.get("text"))]
        last_report = 0.0
        for z in lines:
            text = _clean(z["text"])
            voice, speed = _voice_for(cast, figs.get(z["figur_id"]), text)
            h = hashlib.sha1(f"{voice}|{speed}|{text}".encode()).hexdigest()[:12]
            out = outdir / f"{z['id']}_{h}.wav"
            try:
                if not out.exists():
                    info = tts.synthesize(text, voice, out, speed=speed)
                    dur = info["duration"]
                else:
                    dur = results.get(z["id"], {}).get("duration") or 0
                results[z["id"]] = {"url": f"/tts/{pid}/{out.name}", "duration": round(dur, 2), "hash": h, "voice": voice}
            except Exception as exc:  # eine Zeile darf den Rest nicht stoppen
                job["errors"].append(f"{figs.get(z['figur_id'], {}).get('name', '?')}: {exc}")
            job["done"] += 1
            if time.time() - last_report > 1.5 or job["done"] == job["total"]:
                last_report = time.time()
                with studio._lock:
                    data = studio.load(pid)
                    data["stimmen"] = {**data.get("stimmen", {}), "zeilen": results}
                    studio._log(data, by, "stimmen", f"Zeile {job['done']}/{job['total']} aufgenommen ✓")
                    studio._save(pid, data)
        with studio._lock:
            data = studio.load(pid)
            data["stimmen"] = {**data.get("stimmen", {}), "zeilen": results}
            studio._set_status(data, "stimmen", "pruefen", by)
            msg = "Alle Stimmen aufgenommen – hör mal rein! 🎧"
            if job["errors"]:
                msg += f" ({len(job['errors'])} Fehler)"
            studio._log(data, by, "stimmen", msg)
            studio._save(pid, data)
    finally:
        job["running"] = False
