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
_render_jobs: dict[str, dict] = {}
_start_lock = threading.Lock()          # Projekt -> Fortschritt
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


# Gefühl (Drehbuch) → Sprechstil (nur Stimmen mit mehreren Stilen, z. B. Thorsten emotional)
EMOTION_STYLE = [
    (("flüster", "leise", "whisper"), "whisper"),
    (("wütend", "zornig", "sauer", "schreit", "brüllt", "angry"), "angry"),
    (("überrascht", "staunend", "erstaunt", "verblüfft", "surprised"), "surprised"),
    (("lacht", "lustig", "amüsiert", "verschmitzt", "fröhlich", "kichert", "frech", "amused"), "amused"),
    (("müde", "gähn", "verschlafen", "sleepy"), "sleepy"),
    (("angeekelt", "igitt", "disgust"), "disgusted"),
]
# Gefühl → Sprechtempo (sanft, damit es natürlich bleibt)
EMOTION_TEMPO = [
    (("schluchz", "traurig", "flüster", "müde", "zärtlich", "sanft", "gerührt", "nachdenklich", "ruhig", "leise"), 0.94),
    (("aufgeregt", "hastig", "eilig", "wütend", "ängstlich", "panisch", "überrascht"), 1.06),
]


def _feeling(z: dict) -> str:
    """Gefühlsangabe ohne Klammer-Zusätze (z. B. Umschrift), klein geschrieben."""
    return re.sub(r"\([^)]*\)", " ", z.get("gefuehl") or "").lower()


def _first_match(feel: str, rules: list):
    """Regel, deren Stichwort im Gefühlstext am weitesten vorne steht (erstes Gefühl zählt)."""
    best, best_pos = None, len(feel) + 1
    for words, value in rules:
        for w in words:
            pos = feel.find(w)
            if 0 <= pos < best_pos:
                best, best_pos = value, pos
    return best


def _style_for(voice: str, z: dict, voices: dict) -> str:
    base, _, spk = voice.partition(":")
    speakers = voices.get(base, {}).get("speakers") or []
    if not speakers or (spk and spk != "neutral"):
        return voice                                  # feste Wahl der Sprecher-Regie bleibt
    hit = _first_match(_feeling(z), [(w, st) for w, st in EMOTION_STYLE if st in speakers])
    return f"{base}:{hit}" if hit else voice


def _tempo_for(z: dict) -> float:
    if z.get("tempo"):
        try:
            return max(0.6, min(1.6, float(z["tempo"])))
        except (TypeError, ValueError):
            pass
    return _first_match(_feeling(z), EMOTION_TEMPO) or 1.0


def _pitch_shift(src: Path, dst: Path, semitones: float) -> None:
    """Tonhöhe verschieben (Halbtöne), Tempo bleibt gleich. +4…+6 klingt kindlich."""
    from . import ffmpeg_tools as ff
    ratio = 2 ** (semitones / 12)
    part = dst.with_name(dst.stem + f".{threading.get_ident()}.part{dst.suffix}")
    r = ff._run([ff.FFMPEG, "-y", "-v", "error", "-i", str(src), "-af", f"rubberband=pitch={ratio:.5f}:formant=shifted",
                 "-ar", "22050", "-ac", "1", str(part)])
    if r.returncode != 0 or not part.exists():
        part.unlink(missing_ok=True)
        raise RuntimeError("Tonhöhe ändern fehlgeschlagen: " + (r.stderr or "").strip()[-200:])
    part.replace(dst)


def line_plan(z: dict, cast: dict, figs: dict) -> dict:
    """Alles, was für die Aufnahme einer Zeile nötig ist: gesprochener Text, Stimme+Stil, Tempo, Tonhöhe, Hash."""
    spoken = _clean(z.get("sprechtext") or z.get("text"))
    figur = figs.get(z.get("figur_id"))
    voice, speed = _voice_for(cast, figur, spoken)
    voices = {v["id"]: v for v in _tts().list_voices()}
    voice = _style_for(voice, z, voices)
    speed = round(max(0.5, min(2.0, speed * _tempo_for(z))), 3)
    try:
        pitch = max(-8.0, min(8.0, float((cast.get(z.get("figur_id"), {}) or {}).get("pitch") or 0)))
    except (TypeError, ValueError):
        pitch = 0.0
    h = hashlib.sha1(f"{voice}|{speed}|{spoken}|{pitch}".encode()).hexdigest()[:12]
    return {"text": spoken, "voice": voice, "speed": speed, "pitch": pitch, "hash": h}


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
    pitch: float = 0.0


@router.post("/api/tts/preview")
def preview(req: Preview):
    text = _clean(req.text)[:400]
    if not text:
        raise HTTPException(400, "Kein Text")
    pitch = max(-8.0, min(8.0, float(req.pitch or 0)))
    key = hashlib.sha1(f"{req.voice}|{req.speed}|{text}|{pitch}".encode()).hexdigest()[:16]
    out = TTS_CACHE / "preview" / f"{key}.mp3"
    out.parent.mkdir(exist_ok=True)
    if not out.exists():
        try:
            if pitch:
                raw = out.with_name(out.stem + f".{threading.get_ident()}.roh.wav")
                _tts().synthesize(text, req.voice, raw, speed=req.speed)
                try:
                    _pitch_shift(raw, out, pitch)
                finally:
                    raw.unlink(missing_ok=True)
            else:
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
    with _start_lock:                      # Doppelklick: nur ein Aufnahme-Job je Projekt
        job = _render_jobs.get(pid)
        if job and job["running"]:
            return job
        _render_jobs[pid] = {"running": True, "done": 0, "total": 0, "errors": []}
    try:
        with studio._lock:
            data = studio.load(pid)
    except Exception:
        _render_jobs.pop(pid, None)
        raise
    lines = [(s, z) for s in data["drehbuch"].get("szenen", []) for z in s.get("zeilen", [])
             if z.get("figur_id") and _clean(z.get("text"))]
    if not lines:
        _render_jobs.pop(pid, None)
        raise HTTPException(400, "Im Drehbuch gibt es noch keine Dialogzeilen.")
    job = _render_jobs[pid]
    job["total"] = len(lines)
    threading.Thread(target=_render_worker, args=(pid, req.by, job), daemon=True).start()
    return job


@router.get("/api/projects/{pid}/studio/stimmen/render")
def render_status(pid: str):
    return _render_jobs.get(pid, {"running": False, "done": 0, "total": 0, "errors": []})


def _wav_duration(path: Path) -> float:
    import wave
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate() or 1)


def _render_worker(pid: str, by: str, job: dict) -> None:
    try:
        tts = _tts()
        outdir = TTS_CACHE / pid
        outdir.mkdir(exist_ok=True)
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
            try:
                plan = line_plan(z, cast, figs)
                h, voice = plan["hash"], plan["voice"]
                out = outdir / f"{z['id']}_{h}.wav"
                if not out.exists():
                    if plan["pitch"]:
                        raw = outdir / f"{z['id']}_{h}.{threading.get_ident()}.roh.wav"
                        tts.synthesize(plan["text"], voice, raw, speed=plan["speed"])
                        try:
                            _pitch_shift(raw, out, plan["pitch"])
                        finally:
                            raw.unlink(missing_ok=True)
                    else:
                        tts.synthesize(plan["text"], voice, out, speed=plan["speed"])
                dur = _wav_duration(out)
                results[z["id"]] = {"url": f"/tts/{pid}/{out.name}", "duration": round(dur, 2), "hash": h,
                                    "voice": voice, "speed": plan["speed"], "pitch": plan["pitch"]}
            except Exception as exc:  # eine Zeile darf den Rest nicht stoppen
                results.pop(z["id"], None)          # keinen alten Ton behalten, der den Fehler verdeckt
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
