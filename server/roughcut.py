"""SchnittWerk Studio – Cutterin: automatischer Rohschnitt (Animatic).

Baut aus Storyboard, Stimmen und Drehbuch eine Zeitleiste im Schnitt-Editor:
- Video 1: pro Einstellung das Bild (oder eine gestaltete Platzhalter-Tafel)
- Audio 1: die aufgenommenen Dialogzeilen
- Text 1:  Untertitel zu jeder Dialogzeile
Die Länge jeder Szene richtet sich nach den Stimmen (mindestens Storyboard-Dauer).
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import textwrap
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import ffmpeg_tools as ff
from . import studio

ROOT = Path(__file__).resolve().parent.parent
TTS_CACHE = ROOT / "cache" / "tts"
FONT = next((p for p in (Path("C:/Windows/Fonts/bahnschrift.ttf"), Path("C:/Windows/Fonts/segoeui.ttf"),
                         Path("C:/Windows/Fonts/arial.ttf")) if p.exists()), None)

router = APIRouter()

PALETTE = ["0x1a1c3d", "0x2a1446", "0x0f2b3d", "0x2b1a33", "0x14303a", "0x30203a"]


def _ff_path(p: Path) -> str:
    """Pfad für FFmpeg-Filter (Doppelpunkt nach Laufwerk maskieren)."""
    return str(p).replace("\\", "/").replace(":", "\\:")


def _placeholder(out: Path, w: int, h: int, scene_no: int, shot_no: int, shot: dict, color: str) -> bool:
    """Gestaltete Tafel: großer Titel, Einstellungsart, Beschreibung."""
    if not ff.FFMPEG or not FONT:
        return False
    title = f"SZENE {scene_no}  ·  EINSTELLUNG {shot_no}"
    kind = "  ·  ".join(x for x in (shot.get("einstellung"), shot.get("winkel"), shot.get("bewegung")) if x)
    desc = "\n".join(textwrap.wrap(shot.get("beschreibung") or "", width=52)[:6])
    s = min(w, h) / 1080
    with tempfile.TemporaryDirectory() as td:
        files = {}
        for k, v in (("t", title), ("k", kind), ("d", desc), ("hint", "Platzhalter – das Bild malt später der Bildmaler")):
            fp = Path(td) / f"{k}.txt"
            fp.write_text(v or " ", encoding="utf-8")
            files[k] = _ff_path(fp)
        font = _ff_path(FONT)
        vf = ",".join([
            f"drawbox=x=0:y=0:w=iw:h=ih*0.012:color=0x1ff4ff@0.9:t=fill",
            f"drawbox=x=0:y=ih*0.988:w=iw:h=ih*0.012:color=0xff3df2@0.9:t=fill",
            f"drawtext=fontfile='{font}':textfile='{files['t']}':fontcolor=0x1ff4ff:fontsize={int(54*s)}:x=(w-tw)/2:y=h*0.16",
            f"drawtext=fontfile='{font}':textfile='{files['k']}':fontcolor=0xffd23d:fontsize={int(40*s)}:x=(w-tw)/2:y=h*0.27",
            f"drawtext=fontfile='{font}':textfile='{files['d']}':fontcolor=white:fontsize={int(44*s)}:line_spacing={int(14*s)}:x=(w-tw)/2:y=h*0.40",
            f"drawtext=fontfile='{font}':textfile='{files['hint']}':fontcolor=0x9298c9:fontsize={int(26*s)}:x=(w-tw)/2:y=h*0.90",
        ])
        res = ff._run([ff.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}:d=1",
                       "-vf", vf, "-frames:v", "1", str(out)])
    return res.returncode == 0 and out.exists()


def _as_media(appmod, src: Path, name: str, cache: dict, key: str) -> dict | None:
    """Datei als Medium registrieren (einmalig, über Schlüssel wiederverwendet)."""
    known = {m["id"]: m for m in appmod._load_media()}
    if key in cache and cache[key] in known:
        return known[cache[key]]
    media_id = uuid.uuid4().hex[:10]
    target = appmod.MEDIA_DIR / f"{media_id}__{name}"
    shutil.copy2(src, target)
    item = appmod._register_file(target, name)
    cache[key] = item["id"]
    return item


class RoughCutRequest(BaseModel):
    by: str = "Cutterin"


@router.post("/api/projects/{pid}/studio/rohschnitt")
def rough_cut(pid: str, req: RoughCutRequest):
    from . import app as appmod           # erst hier laden (vermeidet Import-Kreis)

    with studio._lock:
        data = studio.load(pid)
    project = appmod.get_project(pid)
    w, h = project["width"], project["height"]
    scenes = data["drehbuch"].get("szenen", [])
    shots = data.get("storyboard", [])
    if not scenes:
        raise HTTPException(400, "Es gibt noch kein Drehbuch mit Szenen.")
    voices = data.get("stimmen", {}).get("zeilen", {})
    cache = dict(data.get("schnitt", {}).get("medien", {}))

    def log(text):
        with studio._lock:
            d = studio.load(pid)
            studio._log(d, req.by, "schnitt", text)
            studio._save(pid, d)

    log("Baue den Rohschnitt zusammen ✂️")
    v_clips, a_clips, t_clips = [], [], []
    t = 0.0
    tmpdir = Path(tempfile.mkdtemp(prefix="sw_rough_"))
    try:
        for si, sc in enumerate(scenes, 1):
            # 1) Stimmen der Szene hintereinander
            lines = [z for z in sc.get("zeilen", []) if z.get("figur_id") and (z.get("text") or "").strip()]
            cursor = t + 0.4
            for z in lines:
                rec = voices.get(z["id"])
                dur = 0.0
                if rec:
                    src = TTS_CACHE / pid / Path(rec["url"]).name
                    if src.exists():
                        m = _as_media(appmod, src, f"Stimme_S{si}_{z['id']}.wav", cache, f"voice:{rec['hash']}:{z['id']}")
                        if m:
                            dur = m["duration"]
                            a_clips.append({"id": uuid.uuid4().hex[:8], "mediaId": m["id"], "start": round(cursor, 3),
                                            "in": 0, "dur": dur, "volume": 1})
                if not dur:                               # ohne Aufnahme: Lesezeit schätzen
                    dur = max(1.6, len(z["text"]) / 14)
                t_clips.append({"id": uuid.uuid4().hex[:8], "mediaId": None, "start": round(cursor, 3), "in": 0,
                                "dur": round(dur, 3), "text": z["text"],
                                "style": {"size": round(h * 0.045), "color": "#ffffff", "x": 50, "y": 88, "box": True}})
                cursor += dur + 0.35
            voice_len = cursor - t + 0.4 if lines else 0

            # 2) Einstellungen der Szene, Dauer passend zu den Stimmen
            my_shots = [s for s in shots if s.get("szene_id") == sc["id"]] or [
                {"id": f"auto_{sc['id']}", "einstellung": "Totale", "beschreibung": sc.get("handlung", ""), "dauer": 4}]
            planned = sum(float(s.get("dauer") or 3) for s in my_shots)
            scene_len = max(planned, voice_len, 2.0)
            factor = scene_len / planned if planned else 1
            st = t
            for ni, shot in enumerate(my_shots, 1):
                dur = float(shot.get("dauer") or 3) * factor
                media = None
                if shot.get("bild", "").startswith("/media/"):
                    fname = Path(shot["bild"]).name
                    media = next((m for m in appmod._load_media() if m["file"] == Path(fname).name or
                                  "/media/" + m["file"] == shot["bild"]), None)
                if not media:
                    key_src = f"{w}x{h}|{si}|{ni}|{shot.get('einstellung')}|{shot.get('winkel')}|{shot.get('bewegung')}|{shot.get('beschreibung')}"
                    key = "tafel:" + hashlib.sha1(key_src.encode()).hexdigest()[:12]
                    img = tmpdir / f"tafel_s{si}_e{ni}.png"
                    known = {m["id"] for m in appmod._load_media()}
                    if not (key in cache and cache[key] in known):
                        if not _placeholder(img, w, h, si, ni, shot, PALETTE[(si - 1) % len(PALETTE)]):
                            raise HTTPException(500, "Platzhalter-Bild konnte nicht erzeugt werden (Schriftart/FFmpeg).")
                    media = _as_media(appmod, img, f"Tafel_S{si}_E{ni}.png", cache, key)
                v_clips.append({"id": uuid.uuid4().hex[:8], "mediaId": media["id"], "start": round(st, 3),
                                "in": 0, "dur": round(dur, 3), "volume": 1})
                st += dur
            t += scene_len
            log(f"Szene {si}/{len(scenes)} geschnitten ✓")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    # 3) Zeitleiste schreiben (vorhandene eigene Spuren V2/A2 bleiben erhalten)
    for tr in project["tracks"]:
        if tr["id"] == "V1":
            tr["clips"] = v_clips
        elif tr["id"] == "A1":
            tr["clips"] = a_clips
        elif tr["id"] == "T1":
            tr["clips"] = t_clips
    appmod.save_project(pid, project)

    with studio._lock:
        d = studio.load(pid)
        d["schnitt"] = {**d.get("schnitt", {}), "medien": cache, "laenge": round(t, 2)}
        studio._set_status(d, "schnitt", "pruefen", req.by)
        studio._log(d, req.by, "schnitt", f"Rohschnitt fertig: {round(t)} Sekunden – schau ihn dir im Schnitt an! 🎬")
        studio._save(pid, d)
    return {"ok": True, "laenge": round(t, 2), "einstellungen": len(v_clips), "zeilen": len(a_clips)}
