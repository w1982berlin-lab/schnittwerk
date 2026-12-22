"""Titelbild (Poster / Vorschaubild) für das Veröffentlichen – offline mit FFmpeg gezeichnet.

Hintergrund: das erste echte Bild aus dem Film (kein Platzhalter), sonst ein Neon-Verlauf.
Darauf: Filmtitel groß, Logline in max. 2 Zeilen, Figuren-Namen, Studio-Rahmen wie Tafeln/Abspann.
"""
from __future__ import annotations

import tempfile
import textwrap
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import ffmpeg_tools as ff
from . import studio
from .export import EXPORT_DIR
from .roughcut import FONT, _ff_path, fit_size, font_for

router = APIRouter()
W, H = 1280, 720


def poster_path(pid: str) -> Path:
    """Je Projekt-ID eine Datei – zwei Projekte mit gleichem Namen teilen sich kein Titelbild."""
    return EXPORT_DIR / f"titelbild_{pid}.png"


def background_image(appmod, project: dict, data: dict) -> Path | None:
    """Erstes Bild auf V1, das KEINE erzeugte Tafel/Abspann ist."""
    generated = {mid for key, mid in data.get("schnitt", {}).get("medien", {}).items() if key.startswith("tafel:")}
    media = {m["id"]: m for m in appmod._load_media()}
    v1 = next((t for t in project["tracks"] if t["id"] == "V1"), {"clips": []})
    for c in sorted(v1["clips"], key=lambda c: c["start"]):
        m = media.get(c.get("mediaId"))
        if m and m["kind"] == "image" and m["id"] not in generated:
            p = appmod.MEDIA_DIR / m["file"]
            if p.is_file():
                return p
    return None


def poster_texts(data: dict) -> tuple[str, list[str], str]:
    title = (data.get("idee", {}).get("titel") or "").strip() or "Unser Film"
    logline = (data.get("drehbuch", {}).get("logline") or data.get("idee", {}).get("idee") or "").strip()
    lines = textwrap.wrap(logline, 58)
    if len(lines) > 2:
        lines = lines[:2]
        lines[1] = lines[1][:55].rstrip(" ,.;") + " …"
    names = [(f.get("name") or "").split("(")[0].strip() for f in data.get("figuren", [])]
    cast = "mit  " + "  ·  ".join(n for n in names if n)[:80] if any(names) else ""
    return title, lines, cast


def render_poster(out: Path, bg: Path | None, title: str, lines: list[str], cast: str) -> bool:
    if not ff.FFMPEG or not FONT:
        return False
    tlines = textwrap.wrap(title, 26)[:2] or ["Unser Film"]           # lange Titel: max. 2 Zeilen, kleiner
    if len(textwrap.wrap(title, 26)) > 2:
        tlines[1] = tlines[1][:24].rstrip(" ,.;") + " …"
    fs = min(fit_size(t, 92, 0.9 * W) for t in tlines)
    lh = fs * 1.1 / H                                                   # Zeilenhöhe als Bildanteil
    with tempfile.TemporaryDirectory() as td:
        files, fonts = {}, {}
        texts = {"c": cast or " ", "b": "SCHNITTWERK STUDIO"}
        texts.update({f"t{i}": t for i, t in enumerate(tlines)})
        texts.update({f"l{i}": line for i, line in enumerate(lines)})
        for k, v in texts.items():
            fp = Path(td) / f"{k}.txt"
            fp.write_text(v, encoding="utf-8", newline="\n")
            files[k] = _ff_path(fp)
            fonts[k] = font_for(v)                                       # Farsi → Schrift mit persischen Buchstaben
        fonts.update({f"t{i}": font_for(" ".join(tlines)) for i in range(len(tlines))})   # Titel einheitlich
        if bg:
            src = ["-i", str(bg)]
            base = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,"
                    "eq=brightness=-0.12:saturation=1.15,vignette=PI/4")
        else:
            src = ["-f", "lavfi", "-i", f"gradients=s={W}x{H}:c0=0x3a1670:c1=0x0b2a4a:x0=0:y0=0:x1={W}:y1={H}:d=1"]
            base = "vignette=PI/4"
        # mit Filmbild: Schrift unten auf dunklem Streifen; ohne: Textblock mittig
        y_t, y_l, y_c = (0.60, 0.79, 0.93) if bg else (0.30, 0.52, 0.70)
        y_t -= (len(tlines) - 1) * lh                                     # zweizeiliger Titel wächst nach oben
        txt = "drawtext=expansion=none:fontfile='{f}':textfile='{t}'"   # expansion=none: „100%“ bleibt Text
        draw = [
            base,
            *(["drawbox=x=0:y=ih*0.56:w=iw:h=ih*0.44:color=black@0.45:t=fill"] if bg else
              [f"drawbox=x=(iw-360)/2:y=ih*{y_t - 0.05:.3f}:w=360:h=3:color=0x1ff4ff@0.8:t=fill",
               f"drawbox=x=(iw-360)/2:y=ih*{y_c + 0.08:.3f}:w=360:h=3:color=0xff3df2@0.8:t=fill"]),
            "drawbox=x=0:y=0:w=iw:h=ih*0.012:color=0x1ff4ff@0.9:t=fill",
            "drawbox=x=0:y=ih*0.988:w=iw:h=ih*0.012:color=0xff3df2@0.9:t=fill",
            txt.format(f=fonts["b"], t=files["b"]) + ":fontcolor=0x1ff4ff:fontsize=24:x=(w-tw)/2:y=h*0.06",
            *(txt.format(f=fonts[f"t{i}"], t=files[f"t{i}"]) + f":fontcolor=0xffd23d:fontsize={fs}:y_align=font:"
              f"borderw=4:bordercolor=black@0.7:x=(w-tw)/2:y=h*{y_t + i * lh:.4f}" for i in range(len(tlines))),
            *(txt.format(f=fonts[f"l{i}"], t=files[f"l{i}"]) + ":fontcolor=white:fontsize=30:y_align=font:"
              f"x=(w-tw)/2:y=h*{y_l + i * 0.06:.2f}" for i in range(len(lines))),
            txt.format(f=fonts["c"], t=files["c"]) + f":fontcolor=0xff8af5:fontsize=24:x=(w-tw)/2:y=h*{y_c}",
        ]
        res = ff._run([ff.FFMPEG, "-y", "-v", "error", *src, "-vf", ",".join(draw), "-frames:v", "1", str(out)])
    return res.returncode == 0 and out.exists()


class PosterRequest(BaseModel):
    by: str = "Art-Direktorin"


def _url(path: Path) -> str:
    return f"/exports/{quote(path.name)}?v={path.stat().st_mtime_ns}"


@router.get("/api/projects/{pid}/titelbild")
def get_poster(pid: str):
    from . import app as appmod
    appmod.get_project(pid)                            # 404, wenn es das Projekt nicht gibt
    path = poster_path(pid)
    return {"url": _url(path) if path.is_file() else None}


@router.post("/api/projects/{pid}/titelbild")
def make_poster(pid: str, req: PosterRequest):
    from . import app as appmod
    project = appmod.get_project(pid)
    with studio._lock:
        data = studio.load(pid)
    title, lines, cast = poster_texts(data)
    bg = background_image(appmod, project, data)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = poster_path(pid)
    tmp = out.with_name(f"{out.stem}.{uuid.uuid4().hex[:8]}.part.png")   # eigener Name: parallele Aufrufe stören sich nicht
    if not render_poster(tmp, bg, title, lines, cast):
        tmp.unlink(missing_ok=True)
        raise HTTPException(500, "Titelbild konnte nicht gezeichnet werden (FFmpeg/Schriftart).")
    from .fsutil import replace_retry
    replace_retry(tmp, out)
    with studio._lock:
        d = studio.load(pid)
        studio._log(d, req.by, "veroeffentlichen", "Titelbild gemalt 🖼️" + (" (mit Filmbild)" if bg else ""))
        studio._save(pid, d)
    return {"ok": True, "url": _url(out), "mit_filmbild": bool(bg), "zeit": time.time()}
