"""SchnittWerk – MP4-Export der Zeitleiste (FFmpeg).

- Video-Spuren von unten nach oben übereinander (Original-Dateien, volle Qualität)
- Standbilder bekommen eine sanfte Bewegung (Zoom rein/raus, „Ken-Burns“)
- Ton: Video-Ton + Audio-Spuren gemischt (Lautstärke je Clip, stumme Spuren weg)
- Texte/Untertitel über ASS (libass) – Farsi wird korrekt von rechts nach links gesetzt
- Läuft im Hintergrund mit Fortschritt; Ergebnis in exports/
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import ffmpeg_tools as ff
from . import studio

ROOT = Path(__file__).resolve().parent.parent
EXPORT_DIR = ROOT / "exports"
EXPORT_DIR.mkdir(exist_ok=True)

router = APIRouter()
_jobs: dict[str, dict] = {}

QUALITY = {
    "vorschau": {"scale": 0.5, "crf": 28, "preset": "veryfast", "abr": "128k"},
    "hd": {"scale": 1.0, "crf": 19, "preset": "medium", "abr": "192k"},
}


# ---------------------------------------------------------------- Hilfen

def _ass_time(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _ass_color(hex_color: str, alpha: int = 0) -> str:
    c = (hex_color or "#ffffff").lstrip("#")
    if len(c) != 6:
        c = "ffffff"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_text(text: str) -> str:
    text = (text or "").replace("\\", "\u29f5").replace("{", "(").replace("}", ")")
    return text.replace("\r", "").replace("\n", "\\N")


def build_ass(text_clips: list[tuple[dict, float]], w: int, h: int, scale: float) -> str:
    """text_clips: (clip, z) – Untertitel/Titel als ASS-Datei."""
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Box,Segoe UI,60,&H00FFFFFF,&H00FFFFFF,&H50000000,&H00000000,-1,0,0,0,100,100,0,0,3,{max(4, round(10*scale))},0,5,{round(w*0.04)},{round(w*0.04)},20,-1",
        f"Style: Plain,Segoe UI,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,{max(2, round(3*scale))},{max(1, round(2*scale))},5,{round(w*0.04)},{round(w*0.04)},20,-1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for clip, z in text_clips:
        st = clip.get("style") or {}
        size = round(float(st.get("size", 60)) * scale)
        x = round(float(st.get("x", 50)) / 100 * w)
        y = round(float(st.get("y", 80)) / 100 * h)
        style = "Box" if st.get("box") else "Plain"
        tags = f"{{\\an5\\pos({x},{y})\\fs{size}\\c{_ass_color(st.get('color'))}&}}"
        lines.append(f"Dialogue: {int(z)},{_ass_time(clip['start'])},{_ass_time(clip['start'] + clip['dur'])},"
                     f"{style},,0,0,0,,{tags}{_ass_text(clip.get('text'))}")
    return "\n".join(lines) + "\n"


def build_command(project: dict, media: dict, quality: str, out: Path, workdir: Path) -> tuple[list[str], float]:
    q = QUALITY.get(quality, QUALITY["hd"])
    W = int(round(project["width"] * q["scale"] / 2) * 2)
    H = int(round(project["height"] * q["scale"] / 2) * 2)
    fps = int(project.get("fps") or 30)
    tracks = project["tracks"]
    duration = max((c["start"] + c["dur"] for t in tracks for c in t["clips"]), default=0.0)
    if duration <= 0:
        raise HTTPException(400, "Die Zeitleiste ist leer – es gibt nichts zu exportieren.")

    inputs: list[str] = []
    vf: list[str] = [f"color=c=black:s={W}x{H}:r={fps}:d={duration:.3f},format=yuv420p[base0]"]
    af: list[str] = []
    audio_labels: list[str] = []
    base = "base0"
    n_in = 0
    vi = 0

    # Video-Spuren: unterste zuerst (Liste ist oben→unten sortiert)
    for track in reversed([t for t in tracks if t["kind"] == "video"]):
        if track.get("hidden"):
            continue
        for ci, c in enumerate(track["clips"]):
            m = media.get(c.get("mediaId"))
            if not m:
                continue
            src = str(ROOT / "media" / m["file"])
            start, dur = float(c["start"]), float(c["dur"])
            frames = max(1, round(dur * fps))
            if m["kind"] == "image":
                inputs += ["-i", src]
                zoom_in = ci % 2 == 0          # abwechselnd rein/raus (wie in der Vorschau)
                z = f"1+0.10*on/{frames}" if zoom_in else f"1.10-0.10*on/{frames}"
                chain = (f"[{n_in}:v]scale={W*2}:{H*2}:force_original_aspect_ratio=decrease,"
                         f"pad={W*2}:{H*2}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,"
                         f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={fps},")
            else:
                inputs += ["-ss", f"{float(c.get('in', 0)):.3f}", "-t", f"{dur:.3f}", "-i", src]
                chain = (f"[{n_in}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,"
                         f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={fps},")
                # Ton aus dem Video
                if m.get("has_audio") and not track.get("muted"):
                    vol = float(c.get("volume", 1))
                    af.append(f"[{n_in}:a]aresample=48000,volume={vol:.3f},adelay={int(start*1000)}:all=1[a{n_in}]")
                    audio_labels.append(f"a{n_in}")
            chain += f"format=yuva420p,trim=duration={dur:.3f},setpts=PTS-STARTPTS+{start:.3f}/TB[v{vi}]"
            vf.append(chain)
            vf.append(f"[{base}][v{vi}]overlay=eof_action=pass:enable='between(t,{start:.3f},{start+dur:.3f})'[base{vi+1}]")
            base = f"base{vi+1}"
            vi += 1
            n_in += 1

    # Audio-Spuren
    for track in [t for t in tracks if t["kind"] == "audio"]:
        if track.get("muted"):
            continue
        for c in track["clips"]:
            m = media.get(c.get("mediaId"))
            if not m:
                continue
            start, dur = float(c["start"]), float(c["dur"])
            inputs += ["-ss", f"{float(c.get('in', 0)):.3f}", "-t", f"{dur:.3f}", "-i", str(ROOT / "media" / m["file"])]
            vol = float(c.get("volume", 1))
            af.append(f"[{n_in}:a]aresample=48000,volume={vol:.3f},adelay={int(start*1000)}:all=1[a{n_in}]")
            audio_labels.append(f"a{n_in}")
            n_in += 1

    # Texte (ASS)
    text_clips = []
    text_tracks = [t for t in tracks if t["kind"] == "text" and not t.get("hidden")]
    for z, track in enumerate(reversed(text_tracks)):
        text_clips += [(c, z) for c in track["clips"] if (c.get("text") or "").strip()]
    final_v = base
    if text_clips:
        (workdir / "texte.ass").write_text(build_ass(text_clips, W, H, q["scale"]), encoding="utf-8")
        vf.append(f"[{base}]ass=texte.ass[vout]")
        final_v = "vout"

    if audio_labels:
        mix = "".join(f"[{l}]" for l in audio_labels)
        af.append(f"{mix}amix=inputs={len(audio_labels)}:normalize=0:dropout_transition=0,"
                  f"alimiter=limit=0.95,apad,atrim=duration={duration:.3f}[aout]")
    else:
        af.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={duration:.3f}[aout]")

    script = ";\n".join(vf + af)
    (workdir / "filter.txt").write_text(script, encoding="utf-8")
    cmd = [ff.FFMPEG, "-y", "-v", "error", "-progress", "pipe:1", "-nostats", *inputs,
           "-/filter_complex", "filter.txt", "-map", f"[{final_v}]", "-map", "[aout]",
           "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-pix_fmt", "yuv420p",
           "-r", str(fps), "-c:a", "aac", "-b:a", q["abr"], "-t", f"{duration:.3f}",
           "-movflags", "+faststart", str(out)]
    return cmd, duration


def _safe(name: str) -> str:
    return re.sub(r"[^\w\-äöüÄÖÜß ]", "_", name).strip()[:60] or "Film"


# ---------------------------------------------------------------- API

class ExportRequest(BaseModel):
    quality: str = "hd"
    by: str = "Mensch"


@router.post("/api/projects/{pid}/export")
def start_export(pid: str, req: ExportRequest):
    from . import app as appmod
    if not ff.FFMPEG:
        raise HTTPException(500, "FFmpeg fehlt.")
    job = _jobs.get(pid)
    if job and job["running"]:
        return job
    project = appmod.get_project(pid)
    media = {m["id"]: m for m in appmod._load_media()}
    stamp = time.strftime("%Y-%m-%d_%H-%M")
    out = EXPORT_DIR / f"{_safe(project['name'])}_{stamp}_{req.quality}.mp4"
    workdir = Path(tempfile.mkdtemp(prefix="sw_export_"))
    cmd, duration = build_command(project, media, req.quality, out, workdir)
    job = {"id": uuid.uuid4().hex[:8], "running": True, "progress": 0.0, "file": None, "error": None,
           "duration": round(duration, 2), "quality": req.quality, "started": time.time()}
    _jobs[pid] = job
    threading.Thread(target=_run, args=(pid, cmd, workdir, out, duration, job, req.by), daemon=True).start()
    return job


@router.get("/api/projects/{pid}/export")
def export_status(pid: str):
    return _jobs.get(pid, {"running": False, "progress": 0, "file": None, "error": None})


@router.get("/api/exports")
def list_exports():
    files = sorted(EXPORT_DIR.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"name": p.name, "url": f"/exports/{p.name}", "size": p.stat().st_size, "time": p.stat().st_mtime}
            for p in files]


@router.get("/exports/{name}")
def serve_export(name: str):
    path = (EXPORT_DIR / name).resolve()
    if path.parent != EXPORT_DIR.resolve() or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


def _studio_log(pid: str, by: str, text: str, status: str | None = None) -> None:
    try:
        with studio._lock:
            d = studio.load(pid)
            if status:
                studio._set_status(d, "veroeffentlichen", status, by)
            studio._log(d, by, "veroeffentlichen", text)
            studio._save(pid, d)
    except Exception:
        pass  # Export soll nie am Verlauf scheitern


def _run(pid, cmd, workdir, out, duration, job, by):
    _studio_log(pid, "Produzentin", f"Film wird gerendert ({job['quality']}) 🎞️", "arbeit")
    try:
        proc = subprocess.Popen(cmd, cwd=workdir, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for line in proc.stdout:
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    us = int(line.split("=", 1)[1])
                    job["progress"] = round(min(0.99, us / 1e6 / duration), 3)
                except ValueError:
                    pass
        err = proc.stderr.read()
        proc.wait()
        if proc.returncode != 0 or not out.exists():
            job["error"] = (err.strip().splitlines() or ["Unbekannter FFmpeg-Fehler"])[-1][:400]
            _studio_log(pid, "Produzentin", f"Export fehlgeschlagen: {job['error']}")
        else:
            job["progress"] = 1.0
            job["file"] = f"/exports/{out.name}"
            job["seconds"] = round(time.time() - job["started"], 1)
            _studio_log(pid, "Produzentin", f"Film fertig: {out.name} 🎉 (in {job['seconds']} s)", "pruefen")
    except Exception as exc:
        job["error"] = str(exc)
    finally:
        job["running"] = False
        for p in workdir.glob("*"):
            p.unlink(missing_ok=True)
        workdir.rmdir()
