"""Film-Check: prüft das fertige Video selbst (nicht nur die Texte) – Länge, Lautheit, Spitzen,
schwarze Löcher, Stille-Löcher. Ergebnis als kinderleichte ✅/⚠️-Liste für die Station „Qualität“."""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import ffmpeg_tools as ff
from . import studio
from .export import EXPORT_DIR, SILENT_LUFS, _jobs, list_exports

router = APIRouter()

LUFS_OK = (-20.0, -12.0)        # Online-Videos liegen bei etwa −16 LUFS
PEAK_MAX = -1.0                 # dBFS – darüber kann es auf Handys krächzen
BLACK_MIN, SILENCE_MIN = 0.5, 3.0


def measure(path: Path) -> dict:
    """Ein FFmpeg-Durchlauf: blackdetect (verkleinertes Bild, schnell) + silencedetect + ebur128."""
    r = subprocess.run([ff.FFMPEG, "-hide_banner", "-nostats", "-i", str(path),
                        "-vf", f"scale=320:-2,blackdetect=d={BLACK_MIN}:pix_th=0.10",
                        "-af", f"silencedetect=n=-45dB:d={SILENCE_MIN},ebur128=peak=true:framelog=quiet",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    log = r.stderr
    duration = float(ff.probe(path).get("duration") or 0)
    blacks = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    silences = [(s, ends[i] if i < len(ends) else duration) for i, s in enumerate(starts)]
    summary = log[log.rfind("Summary:"):] if "Summary:" in log else ""
    lufs = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    peak = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
    return {"duration": duration, "blacks": blacks, "silences": silences,
            "lufs": float(lufs.group(1)) if lufs else None,
            "peak": float(peak.group(1)) if peak and peak.group(1) != "-inf" else None}


def _t(sec: float) -> str:
    return f"{int(sec // 60)}:{sec % 60:04.1f}"


def evaluate(m: dict, expected: float) -> list[dict]:
    """Messwerte → Prüfpunkte. Geplante Blenden am Anfang/Ende zählen nicht als „schwarzes Loch“."""
    d = m["duration"]
    checks = []
    diff = abs(d - expected)
    checks.append({"id": "laenge", "icon": "⏱️", "name": "Länge", "ok": diff <= 0.5,
                   "text": f"{d:.1f} s – passt zur Zeitleiste" if diff <= 0.5 else
                   f"{d:.1f} s, die Zeitleiste ist {expected:.1f} s lang"})
    lufs = m["lufs"]
    if lufs is not None and lufs <= SILENT_LUFS:     # ebur128: digitale Stille = −70 LUFS
        lufs = None
    ok = lufs is not None and LUFS_OK[0] <= lufs <= LUFS_OK[1]
    checks.append({"id": "lautheit", "icon": "🔊", "name": "Lautstärke", "ok": ok,
                   "text": "kein Ton gefunden" if lufs is None else f"{lufs:.1f} LUFS – " +
                   ("genau richtig für Online-Videos" if ok else "zu leise" if lufs < LUFS_OK[0] else "zu laut")})
    peak = m["peak"]
    ok = peak is None or peak <= PEAK_MAX
    checks.append({"id": "spitzen", "icon": "📈", "name": "Keine Übersteuerung", "ok": ok,
                   "text": "kein Ton" if peak is None else f"lauteste Stelle {peak:.1f} dB" + ("" if ok else " – kann krächzen")})
    def edge_fade(a, b):                             # gewollte Blende am Anfang (≤ 2 s) oder Ende (≤ 3 s)
        return (a <= 1.2 and b <= 2.0) or (b >= d - 0.3 and b - a <= 3.0)
    holes = [(a, b) for a, b in m["blacks"] if not edge_fade(a, b)]
    checks.append({"id": "schwarz", "icon": "🌑", "name": "Keine schwarzen Löcher", "ok": not holes,
                   "text": "Bild durchgehend da" if not holes else
                   "schwarz bei " + ", ".join(f"{_t(a)}–{_t(b)}" for a, b in holes[:4])})
    quiet = [(a, b) for a, b in m["silences"] if b - a >= SILENCE_MIN]
    checks.append({"id": "stille", "icon": "🔇", "name": "Keine Stille-Löcher", "ok": not quiet,
                   "text": "Ton durchgehend da" if not quiet else
                   "still bei " + ", ".join(f"{_t(a)}–{_t(b)}" for a, b in quiet[:4])})
    return checks


class CheckRequest(BaseModel):
    by: str = "Prüfer"


@router.get("/api/projects/{pid}/filmcheck")
def get_check(pid: str):
    with studio._lock:
        return studio.load(pid).get("filmcheck") or {}


@router.post("/api/projects/{pid}/filmcheck")
def run_check(pid: str, req: CheckRequest):
    from . import app as appmod
    project = appmod.get_project(pid)
    if _jobs.get(pid, {}).get("running"):
        raise HTTPException(409, "Das Video wird gerade noch gemacht – danach prüfen.")
    files = list_exports(projekt=pid)
    if not files:
        raise HTTPException(400, "Es gibt noch kein Video – zuerst ⚡ Schnell-Video oder 💎 HD-Video machen.")
    path = EXPORT_DIR / files[0]["name"]
    expected = max((c["start"] + c["dur"] for t in project["tracks"] for c in t["clips"]), default=0.0)
    started = time.time()
    checks = evaluate(measure(path), expected)
    result = {"datei": files[0]["name"], "t": time.time(), "sekunden": round(time.time() - started, 1),
              "ok": all(c["ok"] for c in checks), "punkte": checks}
    with studio._lock:
        d = studio.load(pid)
        d["filmcheck"] = result
        good = sum(c["ok"] for c in checks)
        studio._log(d, req.by, "qualitaet",
                    f"Film-Check {good}/{len(checks)} {'✅ alles gut' if result['ok'] else '⚠️ bitte nachbessern'}")
        studio._save(pid, d)
    return result
