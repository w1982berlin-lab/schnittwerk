"""SchnittWerk – MP4-Export der Zeitleiste (FFmpeg).

- Video-Spuren von unten nach oben übereinander (Original-Dateien, volle Qualität)
- Standbilder bekommen eine sanfte Bewegung (Zoom rein/raus, „Ken-Burns“)
- Ton: Video-Ton + Audio-Spuren gemischt (Lautstärke je Clip, stumme Spuren weg)
- Texte/Untertitel über ASS (libass) – Farsi wird korrekt von rechts nach links gesetzt
- Läuft im Hintergrund mit Fortschritt; Ergebnis in exports/
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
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
from .fsutil import remove_all, replace_retry

ROOT = Path(__file__).resolve().parent.parent
EXPORT_DIR = ROOT / "exports"
EXPORT_DIR.mkdir(exist_ok=True)

router = APIRouter()
_jobs: dict[str, dict] = {}
_start_lock = threading.Lock()


def _running_any() -> bool:
    return any(j.get("running") for j in _jobs.values())

QUALITY = {
    "vorschau": {"scale": 0.5, "crf": 28, "preset": "veryfast", "abr": "128k", "seg_crf": 16},
    "hd": {"scale": 1.0, "crf": 19, "preset": "medium", "abr": "192k", "seg_crf": 12},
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


SEG_VERSION = "seg4"
SEG_DIR = ROOT / "cache" / "segments"


MOTIONS = ("zoom_in", "zoom_out", "push", "still", "pan_lr", "pan_rl", "shake")


def motion_expr(motion: str, frames: int, fps: int) -> tuple[str, str, str]:
    """Kamerabewegung auf Standbild → (Zoom, Position x 0..1, Position y 0..1) als FFmpeg-Ausdrücke.
    Gleiche Formeln wie die Vorschau in web/app.js (motionAt). Keine Kommas (Filtertrenner!)."""
    p = f"(in/{max(1, frames - 1)})"
    e = f"({p}*{p}*(3-2*{p}))"                       # weich anfahren und abbremsen
    sec = f"(in/{fps})"
    table = {
        "zoom_in": (f"(1+0.10*{p})", "0.5", "0.5"),
        "zoom_out": (f"(1.10-0.10*{p})", "0.5", "0.5"),
        "push": (f"(1+0.16*{e})", "0.5", "0.5"),
        "still": (f"(1.02+0.02*{p})", "0.5", "0.5"),
        "pan_lr": ("1.12", e, "0.5"),
        "pan_rl": ("1.12", f"(1-{e})", "0.5"),
        "shake": ("1.06", f"(0.5+0.25*sin({sec}*5.1)+0.1*sin({sec}*11.3))", f"(0.5+0.25*sin({sec}*4.3+1))"),
    }
    return table.get(motion, table["zoom_in"])


def fade_times(clip: dict) -> tuple[float, float]:
    """Ein-/Ausblende in Sekunden, jeweils höchstens die halbe Cliplänge."""
    dur = max(0.0, float(clip.get("dur") or 0))
    def num(v):
        try:
            return min(max(float(v or 0), 0.0), dur / 2)
        except (TypeError, ValueError):
            return 0.0
    return num(clip.get("fade_in")), num(clip.get("fade_out"))


def _fade_filter(clip: dict, frames: int, fps: int, alpha: bool) -> str:
    """Ab-/Aufblende: unterste Spur nach Schwarz, obere Spuren durchsichtig (darunter scheint durch)."""
    fi, fo = fade_times(clip)
    a = ":alpha=1" if alpha else ""
    out = ""
    if fi > 0:
        out += f",fade=t=in:st=0:d={fi:.3f}{a}"
    if fo > 0:
        out += f",fade=t=out:st={max(0.0, frames / fps - fo):.3f}:d={fo:.3f}{a}"
    return out


def _seg_key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in (SEG_VERSION, *parts)).encode("utf-8")).hexdigest()[:20]


def _seg_codec(alpha: bool, q: dict) -> list[str]:
    """Zwischenformat: unterste Spur H.264 (fast verlustfrei), obere Spuren FFV1 mit Transparenz."""
    if alpha:
        return ["-c:v", "ffv1", "-level", "3", "-slices", "4", "-pix_fmt", "yuva420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(q["seg_crf"]), "-pix_fmt", "yuv420p", "-g", "30"]


def build_plan(project: dict, media: dict, quality: str, out: Path, workdir: Path) -> dict:
    """Export in zwei Stufen:
    1. Jede Einstellung einzeln als kurzer Zwischenclip (parallel, mit Zwischenspeicher → schnelle Neu-Exporte)
    2. Pro Spur Clips nahtlos verketten, übereinanderlegen, Texte + Ton dazu, fertig codieren.
    So bleibt der Filtergraph klein – ein Riesengraph mit vielen Eingängen bleibt in HD hängen."""
    q = QUALITY.get(quality, QUALITY["hd"])
    W = int(round(project["width"] * q["scale"] / 2) * 2)
    H = int(round(project["height"] * q["scale"] / 2) * 2)
    fps = int(project.get("fps") or 30)
    tracks = project["tracks"]
    duration = max((c["start"] + c["dur"] for t in tracks for c in t["clips"]), default=0.0)
    if duration <= 0:
        raise HTTPException(400, "Die Zeitleiste ist leer – es gibt nichts zu exportieren.")
    total_frames = max(1, round(duration * fps))
    fr = lambda sec: round(float(sec) * fps)          # Zeit → Bildnummer (festes Raster, keine Drift)
    SEG_DIR.mkdir(parents=True, exist_ok=True)
    base_cmd = [ff.FFMPEG, "-y", "-v", "error", "-nostdin"]

    segments: dict[str, dict] = {}                     # key → {cmd, out, frames}
    track_lists: list[Path] = []
    audio_inputs: list[str] = []
    af: list[str] = []
    audio_labels: list[str] = []
    music_labels: list[str] = []
    n_ain = 0

    def add_segment(key: str, cmd_in: list[str], vf: str, frames: int, alpha: bool) -> Path:
        path = SEG_DIR / f"{key}.mkv"
        if path.exists():
            try:
                os.utime(path)                      # frisch halten: Aufräumen löscht nur lange Unbenutztes
            except OSError:
                pass
        elif key not in segments:
            segments[key] = {"out": path, "frames": frames,
                             "cmd": [*base_cmd, *cmd_in, "-vf", vf, "-frames:v", str(frames), "-an",
                                     *_seg_codec(alpha, q), "-r", str(fps)]}
        return path

    video_tracks = [t for t in reversed([t for t in tracks if t["kind"] == "video"])   # unten → oben
                    if not t.get("hidden") and any(media.get(c.get("mediaId")) for c in t["clips"])]
    for ti, track in enumerate(video_tracks):
        alpha = ti > 0                                 # unterste Spur deckend, darüber mit Transparenz
        pix = "yuva420p" if alpha else "yuv420p"
        files: list[Path] = []
        cursor = 0                                     # in Bildern
        order = sorted(range(len(track["clips"])), key=lambda i: track["clips"][i]["start"])
        for ci in order:
            c = track["clips"][ci]
            m = media.get(c.get("mediaId"))
            if not m:
                continue
            src = ROOT / "media" / m["file"]
            try:
                st = src.stat()
                sig = f"{m['file']}:{st.st_size}:{int(st.st_mtime)}"
            except OSError:
                continue
            f0, f1 = max(fr(c["start"]), cursor), fr(float(c["start"]) + float(c["dur"]))
            if f1 <= f0:
                continue
            if f0 > cursor:                            # Lücke: transparent (unterste Spur: schwarz)
                n = f0 - cursor
                key = _seg_key("gap", n, W, H, fps, alpha, q["seg_crf"])
                files.append(add_segment(key, ["-f", "lavfi", "-i", f"color=c=black@0.0:s={W}x{H}:r={fps}"],
                                         f"format={pix}", n, alpha))
            frames = f1 - f0
            fade = _fade_filter(c, frames, fps, alpha)
            fit = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
                   f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1")
            if m["kind"] == "image":
                motion = c.get("motion") or ("zoom_in" if ci % 2 == 0 else "zoom_out")   # Standard: abwechselnd rein/raus
                z, fx, fy = motion_expr(motion, frames, fps)
                ox, oy = f"(W*(1-1/{z})*{fx})", f"(H*(1-1/{z})*{fy})"      # linke obere Ecke des Bildausschnitts
                ww, hh = f"(W/{z})", f"(H/{z})"
                vf = (f"{fit},format=yuv420p,"     # Kamerabewegung per Perspektive direkt in Zielgröße
                      f"perspective=x0='{ox}':y0='{oy}':x1='{ox}+{ww}':y1='{oy}':x2='{ox}':y2='{oy}+{hh}':"
                      f"x3='{ox}+{ww}':y3='{oy}+{hh}':interpolation=linear:eval=frame:sense=source,format={pix}{fade}")
                key = _seg_key("img", sig, frames, W, H, fps, motion, alpha, q["seg_crf"], fade)
                files.append(add_segment(key, ["-loop", "1", "-framerate", str(fps), "-i", str(src)], vf, frames, alpha))
            else:
                t_in = float(c.get("in", 0))
                vf = f"{fit},fps={fps},tpad=stop_mode=clone:stop_duration={frames / fps + 1:.3f},format={pix}{fade}"
                key = _seg_key("vid", sig, f"{t_in:.3f}", frames, W, H, fps, alpha, q["seg_crf"], fade)
                files.append(add_segment(key, ["-ss", f"{t_in:.3f}", "-i", str(src)], vf, frames, alpha))
                if m.get("has_audio") and not track.get("muted"):
                    vol = float(c.get("volume", 1))
                    audio_inputs += ["-ss", f"{t_in:.3f}", "-t", f"{frames / fps:.3f}", "-vn", "-i", str(src)]
                    af.append(f"[{n_ain}:a]aresample=48000,volume={vol:.3f},adelay={int(f0 / fps * 1000)}:all=1[a{n_ain}]")
                    audio_labels.append(f"a{n_ain}")
                    n_ain += 1
            cursor = f1
        if files:
            lst = workdir / f"spur{ti}.txt"
            lst.write_text("ffconcat version 1.0\n" + "".join(
                f"file '{p.as_posix()}'\n" for p in files), encoding="utf-8", newline="\n")
            track_lists.append(lst)

    # Audio-Spuren: erste Audiospur = Dialog, weitere = Musik/Geräusche (werden unter Dialog abgesenkt)
    for ti, track in enumerate([t for t in tracks if t["kind"] == "audio"]):
        if track.get("muted"):
            continue
        is_music = ti > 0 and track.get("duck", True)
        for c in track["clips"]:
            m = media.get(c.get("mediaId"))
            if not m or not (ROOT / "media" / m["file"]).is_file():
                continue                            # Datei fehlt → Clip überspringen statt Export abbrechen
            start, dur = float(c["start"]), float(c["dur"])
            audio_inputs += ["-ss", f"{float(c.get('in', 0)):.3f}", "-t", f"{dur:.3f}", "-vn",
                             "-i", str(ROOT / "media" / m["file"])]
            vol = float(c.get("volume", 1))
            af.append(f"[{n_ain}:a]aresample=48000,volume={vol:.3f},adelay={int(start * 1000)}:all=1[a{n_ain}]")
            (music_labels if is_music else audio_labels).append(f"a{n_ain}")
            n_ain += 1

    def mix(labels: list[str], name: str) -> None:
        if len(labels) == 1:
            af.append(f"[{labels[0]}]anull[{name}]")
        else:
            af.append("".join(f"[{l}]" for l in labels) +
                      f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0[{name}]")

    tail = f"alimiter=limit=0.95,apad,atrim=duration={duration:.3f}[aout]"
    if audio_labels and music_labels:
        mix(audio_labels, "dlg")                       # Ducking: Musik leiser, sobald gesprochen wird
        mix(music_labels, "mus")
        # apad: Dialog mit Stille bis zum Filmende verlängern – sonst endet sidechaincompress (und damit die
        # Musik) mit dem letzten gesprochenen Satz. tail/atrim schneidet am Ende sauber ab.
        af.append("[dlg]apad,asplit=2[dlg1][dlgsc]")
        af.append("[mus][dlgsc]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=450:makeup=1[musd]")
        af.append(f"[dlg1][musd]amix=inputs=2:normalize=0:dropout_transition=0,{tail}")
    elif audio_labels or music_labels:
        mix(audio_labels or music_labels, "all")
        af.append(f"[all]{tail}")
    mix_wav = workdir / "ton.wav"
    audio_cmd = None
    if af:
        (workdir / "ton.txt").write_text(";\n".join(af), encoding="utf-8")
        audio_cmd = [*base_cmd, *audio_inputs, "-/filter_complex", "ton.txt", "-map", "[aout]",
                     "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(mix_wav)]

    # Stufe 2: Spuren übereinander, Texte, Ton
    inputs: list[str] = []
    vf = [f"color=c=black:s={W}x{H}:r={fps}:d={total_frames / fps:.4f},format=yuv420p[base0]"]
    base = "base0"
    for i, lst in enumerate(track_lists):
        inputs += ["-f", "concat", "-safe", "0", "-i", lst.name]
        vf.append(f"[{i}:v]setpts=PTS-STARTPTS[t{i}]")
        vf.append(f"[{base}][t{i}]overlay=eof_action=pass:format=auto[ov{i}]")
        base = f"ov{i}"
    text_clips = []
    text_tracks = [t for t in tracks if t["kind"] == "text" and not t.get("hidden")]
    for z, track in enumerate(reversed(text_tracks)):
        text_clips += [(c, z) for c in track["clips"] if (c.get("text") or "").strip()]
    if text_clips:
        (workdir / "texte.ass").write_text(build_ass(text_clips, W, H, q["scale"]), encoding="utf-8")
        vf.append(f"[{base}]ass=texte.ass[vout]")
    else:
        vf.append(f"[{base}]null[vout]")
    if audio_cmd:
        inputs += ["-i", mix_wav.name]
        amap = f"{len(track_lists)}:a"
    else:
        vf.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={duration:.3f}[aout]")
        amap = "[aout]"
    (workdir / "filter.txt").write_text(";\n".join(vf), encoding="utf-8")
    final_cmd = [*base_cmd, "-progress", "pipe:1", "-nostats", *inputs,
                 "-/filter_complex", "filter.txt", "-map", "[vout]", "-map", amap,
                 "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-pix_fmt", "yuv420p",
                 "-r", str(fps), "-c:a", "aac", "-b:a", q["abr"], "-t", f"{duration:.3f}",
                 "-movflags", "+faststart", str(out)]
    return {"segments": list(segments.values()), "audio_cmd": audio_cmd, "final_cmd": final_cmd,
            "duration": duration, "frames": total_frames, "workdir": workdir, "out": out}


def _clean_segment_cache(max_age_days: int = 14) -> None:
    limit = time.time() - max_age_days * 86400
    for p in SEG_DIR.glob("*"):
        try:
            if p.stat().st_mtime < limit:
                p.unlink()
        except OSError:
            pass


def _render_segment(seg: dict) -> str | None:
    """Einen Zwischenclip rendern (atomar: erst .part, dann umbenennen). Fehlertext oder None."""
    part = seg["out"].with_name(seg["out"].stem + f".{uuid.uuid4().hex[:6]}.part.mkv")
    r = subprocess.run([*seg["cmd"], str(part)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 or not part.exists():
        part.unlink(missing_ok=True)
        return (r.stderr.strip().splitlines() or ["Zwischenclip fehlgeschlagen"])[-1][:400]
    part.replace(seg["out"])
    return None


TARGET_LUFS, TARGET_PEAK_DB = -16.0, -1.5
SILENT_LUFS = -69.5                               # ebur128: digitale Stille = −70.0 LUFS            # wie Online-Videos; Spitzen mit etwas Luft


def loudness(path: Path) -> tuple[float | None, float | None]:
    """Integrierte Lautheit (LUFS) und echte Spitze (dBFS) per ebur128."""
    r = subprocess.run([ff.FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-af",
                        "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    summary = r.stderr[r.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    pk = re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    return (float(i.group(1)) if i else None), (float(pk.group(1)) if pk else None)


def normalize_wav(wav: Path) -> float:
    """Ganzen Ton mit EINER festen Verstärkung auf ≈ −16 LUFS bringen (kein Pumpen: Abstände wie Musik-unter-
    Sprache bleiben exakt). Ein Limiter fängt nur seltene Spitzen ab. Gibt die Verstärkung in dB zurück."""
    lufs, _peak = loudness(wav)
    if lufs is None or lufs <= SILENT_LUFS:          # stumm (ebur128 meldet genau −70) → nichts tun
        return 0.0
    gain = max(-12.0, min(15.0, TARGET_LUFS - lufs))
    if abs(gain) < 0.3:
        return 0.0
    out = wav.with_name(wav.stem + "_norm.wav")
    limit = 10 ** (TARGET_PEAK_DB / 20)
    r = subprocess.run([ff.FFMPEG, "-y", "-v", "error", "-i", str(wav), "-af",
                        f"volume={gain:.2f}dB,alimiter=limit={limit:.3f}:level=0:attack=5:release=60",
                        "-c:a", "pcm_s16le", "-ar", "48000", str(out)],
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode == 0 and out.exists():
        os.replace(out, wav)
        return gain
    out.unlink(missing_ok=True)
    return 0.0


def run_plan(plan: dict, on_progress=None, workers: int = 4) -> None:
    """Plan ausführen. Fortschritt 0..1 über on_progress. Wirft RuntimeError bei Fehlern."""
    report = on_progress or (lambda f: None)
    segs = plan["segments"]
    todo = sum(s["frames"] for s in segs)
    w1 = 0.6 * todo / (todo + plan["frames"]) if todo else 0.0    # Anteil Stufe 1 am Gesamtfortschritt
    done = 0
    if segs:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {pool.submit(_render_segment, s): s for s in segs}
            for fut in as_completed(futures):
                err = fut.result()
                if err:
                    for f in futures:
                        f.cancel()
                    raise RuntimeError(f"Einstellung konnte nicht gerendert werden: {err}")
                done += futures[fut]["frames"]
                report(w1 * done / todo)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if plan["audio_cmd"]:
        r = subprocess.run(plan["audio_cmd"], cwd=plan["workdir"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=flags)
        if r.returncode != 0:
            raise RuntimeError("Ton-Mischung fehlgeschlagen: " +
                               (r.stderr.strip().splitlines() or ["?"])[-1][:400])
        normalize_wav(plan["workdir"] / "ton.wav")
    errlog = plan["workdir"] / "ffmpeg_err.txt"
    with open(errlog, "w", encoding="utf-8", errors="replace") as ef:
        proc = subprocess.Popen(plan["final_cmd"], cwd=plan["workdir"], stdout=subprocess.PIPE, stderr=ef,
                                text=True, encoding="utf-8", errors="replace", creationflags=flags)
        for line in proc.stdout:
            if line.startswith("out_time_us="):
                try:
                    sec = int(line.split("=", 1)[1]) / 1e6
                    report(w1 + (1 - w1) * min(0.99, sec / plan["duration"]))
                except ValueError:
                    pass
        proc.wait()
    if proc.returncode != 0 or not plan["out"].exists():
        lines = errlog.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        raise RuntimeError((lines or ["Unbekannter FFmpeg-Fehler"])[-1][:400])


def _safe(name: str) -> str:
    return re.sub(r"[^\w\-äöüÄÖÜß ]", "_", name).strip()[:60] or "Film"


INDEX = EXPORT_DIR / "_projekte.json"          # Video-Datei → Projekt-id (Namen können doppelt sein)
_index_lock = threading.Lock()


def _read_index() -> dict:
    try:
        d = json.loads(INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}         # kaputte Datei → leer statt Absturz


def _remember_export(name: str, pid: str) -> None:
    with _index_lock:
        running = {j.get("out") for j in _jobs.values() if j.get("running")}   # Datei entsteht erst am Ende
        idx = {k: v for k, v in _read_index().items() if (EXPORT_DIR / k).exists() or k in running}
        idx[name] = pid
        tmp = INDEX.with_name(f"_projekte_{uuid.uuid4().hex[:6]}.tmp")
        tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
        replace_retry(tmp, INDEX)


# ---------------------------------------------------------------- API

class ExportRequest(BaseModel):
    quality: str = "hd"
    by: str = "Mensch"


@router.post("/api/projects/{pid}/export")
def start_export(pid: str, req: ExportRequest):
    from . import app as appmod
    if not ff.FFMPEG:
        raise HTTPException(500, "FFmpeg fehlt.")
    if req.quality not in QUALITY:
        raise HTTPException(400, "Qualität muss vorschau oder hd sein.")
    with _start_lock:                           # Doppelklick: nur ein Export je Projekt
        job = _jobs.get(pid)
        if job and job["running"]:
            return job
        project = appmod.get_project(pid)
        media = {m["id"]: m for m in appmod._load_media()}
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        out = EXPORT_DIR / f"{_safe(project['name'])}_{stamp}_{req.quality}.mp4"
        _remember_export(out.name, pid)
        if not _running_any():
            _clean_segment_cache()              # nur aufräumen, wenn kein anderer Export Zwischenclips braucht
        workdir = Path(tempfile.mkdtemp(prefix="sw_export_"))
        try:
            plan = build_plan(project, media, req.quality, out, workdir)
        except Exception:
            shutil.rmtree(workdir, ignore_errors=True)
            raise
        job = {"id": uuid.uuid4().hex[:8], "running": True, "progress": 0.0, "file": None, "error": None,
               "duration": round(plan["duration"], 2), "quality": req.quality, "started": time.time(),
               "segments_new": len(plan["segments"]), "out": out.name}
        _jobs[pid] = job
    threading.Thread(target=_run, args=(pid, plan, job, req.by), daemon=True).start()
    return job


@router.get("/api/projects/{pid}/export")
def export_status(pid: str):
    return _jobs.get(pid, {"running": False, "progress": 0, "file": None, "error": None})


@router.get("/api/exports")
def list_exports(projekt: str | None = None):
    files = sorted(EXPORT_DIR.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    if projekt:                                  # nur Videos dieses Projekts
        from . import app as appmod
        prefix = _safe(appmod.get_project(projekt)["name"]) + "_"
        idx = _read_index()                      # sicher über die id; alte Videos ohne Eintrag: über den Namen
        files = [p for p in files if idx.get(p.name) == projekt or
                 (p.name not in idx and p.name.startswith(prefix))]
    return [{"name": p.name, "url": f"/exports/{p.name}", "size": p.stat().st_size, "time": p.stat().st_mtime}
            for p in files]


def _export_file(name: str) -> Path:
    path = (EXPORT_DIR / name).resolve()
    if path.parent != EXPORT_DIR.resolve() or not path.is_file() or path.suffix.lower() != ".mp4":
        raise HTTPException(404, "Video nicht gefunden")
    return path


@router.delete("/api/exports/{name}")
def delete_export(name: str):
    if _running_any():
        raise HTTPException(409, "Gerade wird ein Video gemacht – bitte kurz warten.")
    path = _export_file(name)
    size = path.stat().st_size
    if not remove_all([path]):
        raise HTTPException(409, "Das Video läuft gerade (Player/Download) – kurz stoppen und nochmal versuchen.")
    return {"ok": True, "frei_mb": round(size / 1048576, 1)}


class CleanRequest(BaseModel):
    behalten: int = 3


@router.post("/api/projects/{pid}/exports/aufraeumen")
def clean_exports(pid: str, req: CleanRequest):
    """Alte Videos dieses Projekts löschen, die neuesten `behalten` bleiben."""
    if _running_any():
        raise HTTPException(409, "Gerade wird ein Video gemacht – bitte kurz warten.")
    keep = max(1, int(req.behalten))
    old = list_exports(projekt=pid)[keep:]
    freed, done, busy = 0, 0, 0
    for f in old:
        try:
            p = _export_file(f["name"])
            size = p.stat().st_size
        except (HTTPException, OSError):
            continue
        if remove_all([p], tries=10):
            freed, done = freed + size, done + 1
        else:
            busy += 1                            # gerade geöffnet → bleibt, nächstes Mal wieder
    return {"ok": True, "geloescht": done, "offen": busy, "frei_mb": round(freed / 1048576, 1)}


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


def _run(pid, plan, job, by):
    _studio_log(pid, "Produzentin", f"Film wird gerendert ({job['quality']}) 🎞️", "arbeit")
    out = plan["out"]
    try:
        run_plan(plan, lambda f: job.__setitem__("progress", round(min(0.99, f), 3)))
        job["progress"] = 1.0
        job["file"] = f"/exports/{out.name}"
        job["seconds"] = round(time.time() - job["started"], 1)
        _studio_log(pid, "Produzentin", f"Film fertig: {out.name} 🎉 (in {job['seconds']} s)", "pruefen")
    except Exception as exc:
        job["error"] = str(exc)[:400]
        out.unlink(missing_ok=True)
        _studio_log(pid, "Produzentin", f"Export fehlgeschlagen: {job['error']}")
    finally:
        job["running"] = False
        shutil.rmtree(plan["workdir"], ignore_errors=True)
