"""SchnittWerk Studio – Cutterin: automatischer Rohschnitt (Animatic).

Baut aus Storyboard, Stimmen und Drehbuch eine Zeitleiste im Schnitt-Editor:
- Video 1: pro Einstellung das Bild (oder eine gestaltete Platzhalter-Tafel)
- Audio 1: die aufgenommenen Dialogzeilen
- Text 1:  Untertitel zu jeder Dialogzeile
Die Länge jeder Szene richtet sich nach den Stimmen (mindestens Storyboard-Dauer).
"""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import textwrap
from urllib.parse import unquote
from concurrent.futures import ThreadPoolExecutor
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


FONT_ARABIC = next((p for p in (Path("C:/Windows/Fonts/segoeui.ttf"), Path("C:/Windows/Fonts/tahoma.ttf"),
                                Path("C:/Windows/Fonts/arial.ttf")) if p.exists()), None)
_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")


def font_for(text: str) -> str:
    """Bahnschrift (Gaming-Look) hat keine persischen Buchstaben → für Farsi Segoe UI (FFmpeg formt + RTL)."""
    return _ff_path(FONT_ARABIC if FONT_ARABIC and _ARABIC.search(text or "") else FONT)


def fit_size(text: str, base: int, width_px: float) -> int:
    """Schriftgröße so wählen, dass die Zeile in width_px passt (grob: Zeichenbreite ≈ 0,55 × Größe)."""
    return max(18, min(base, int(width_px / (0.55 * max(1, len(text))))))


def _ff_path(p: Path) -> str:
    """Pfad für FFmpeg-Filter (Doppelpunkt nach Laufwerk maskieren)."""
    return str(p).replace("\\", "/").replace(":", "\\:")


def _wrap_desc(text: str, w: int, h: int, s: float) -> tuple[list[str], int, int]:
    """Beschreibung umbrechen: passt sie nicht, Schrift etwas kleiner; notfalls sauber mit „…“ kürzen."""
    text = " ".join(text.split())
    for fs, ls in ((44, 14), (38, 12), (34, 10)):
        chars = max(20, min(64, int(0.84 * w / (0.5 * fs * s))))
        max_lines = max(3, int(0.40 * h / ((fs + ls) * s)))
        lines = textwrap.wrap(text, width=chars)
        if len(lines) <= max_lines:
            return lines, fs, ls
    lines = lines[:max_lines]
    words = lines[-1].split()
    while words and len(" ".join(words)) + 2 > chars:
        words.pop()
    lines[-1] = " ".join(words).rstrip(" ,.;:–-") + " …"
    return lines, fs, ls


FADE = 0.4                                             # Sekunden Ab-/Aufblende zwischen Szenen


def _motion_for(shot: dict, n: int) -> str:
    """Kamerabewegung aus dem Storyboard → Bewegung des Standbilds (Abteilung Animation)."""
    b = (shot.get("bewegung") or "").lower()
    if "schwenk" in b:
        return "pan_lr" if n % 2 else "pan_rl"
    if "fahrt" in b:
        return "push"
    if "zoom" in b:
        return "zoom_in"
    if "hand" in b:
        return "shake"
    if "still" in b:
        return "still"
    return "zoom_in" if n % 2 else "zoom_out"


def snap_cuts(bounds: list[float], speech: list[tuple[float, float]], max_shift: float = 1.5,
              min_len: float = 1.0, pad: float = 0.15) -> list[float]:
    """Schnitt-Handwerk: liegt ein Bildwechsel mitten in einem gesprochenen Satz, wird er in die nächste
    Sprechpause verschoben (kurz vor Satzbeginn oder kurz nach Satzende) – höchstens max_shift Sekunden
    und nur, wenn jede Einstellung mindestens min_len lang bleibt. Anfang und Ende der Szene bleiben fest."""
    out = list(bounds)
    for i in range(1, len(out) - 1):
        b = out[i]
        hit = next(((s, e) for s, e in speech if s + 0.05 < b < e - 0.05), None)
        if not hit:
            continue
        lo, hi = out[i - 1] + min_len, out[i + 1] - min_len
        options = [c for c in (hit[0] - pad, hit[1] + pad)
                   if abs(c - b) <= max_shift and lo <= c <= hi
                   and not any(s + 0.05 < c < e - 0.05 for s, e in speech)]
        if options:
            out[i] = min(options, key=lambda c: abs(c - b))
    return out


def _num(value, default: float = 3.0, low: float = 0.5) -> float:
    """Dauer tolerant lesen: 4, "4", "4s", "4,5 s" → Zahl; Unsinn/negativ → Standard bzw. Untergrenze."""
    import re as _re
    m = _re.search(r"\d+(?:[.,]\d+)?", str(value if value is not None else ""))
    try:
        return max(low, float(m.group().replace(",", "."))) if m else default
    except ValueError:
        return default


def _placeholder(out: Path, w: int, h: int, scene_no: int, shot_no: int, shot: dict, color: str) -> bool:
    """Gestaltete Tafel: großer Titel, Einstellungsart, Beschreibung."""
    if not ff.FFMPEG or not FONT:
        return False
    title = f"SZENE {scene_no}  ·  EINSTELLUNG {shot_no}"
    kind = "  ·  ".join(x for x in (shot.get("einstellung"), shot.get("winkel"), shot.get("bewegung")) if x)
    s = min(w, h) / 1080
    lines, fs, ls = _wrap_desc(shot.get("beschreibung") or "", w, h, s)
    desc = "\n".join(lines)
    with tempfile.TemporaryDirectory() as td:
        files, fonts = {}, {}
        for k, v in (("t", title), ("k", kind), ("d", desc), ("hint", "Platzhalter – das Bild malt später der Bildmaler")):
            fp = Path(td) / f"{k}.txt"
            fp.write_text(v or " ", encoding="utf-8", newline="\n")   # kein CRLF: sonst doppelte Zeilen
            files[k] = _ff_path(fp)
            fonts[k] = font_for(v)
        vf = ",".join([
            f"drawbox=x=0:y=0:w=iw:h=ih*0.012:color=0x1ff4ff@0.9:t=fill",
            f"drawbox=x=0:y=ih*0.988:w=iw:h=ih*0.012:color=0xff3df2@0.9:t=fill",
            f"drawtext=expansion=none:fontfile='{fonts['t']}':textfile='{files['t']}':fontcolor=0x1ff4ff:fontsize={int(54*s)}:x=(w-tw)/2:y=h*0.16",
            f"drawtext=expansion=none:fontfile='{fonts['k']}':textfile='{files['k']}':fontcolor=0xffd23d:fontsize={int(40*s)}:x=(w-tw)/2:y=h*0.27",
            f"drawtext=expansion=none:fontfile='{fonts['d']}':textfile='{files['d']}':fontcolor=white:fontsize={int(fs*s)}:line_spacing={int(ls*s)}:x=(w-tw)/2:y=h*0.40",
            f"drawtext=expansion=none:fontfile='{fonts['hint']}':textfile='{files['hint']}':fontcolor=0x9298c9:fontsize={int(26*s)}:x=(w-tw)/2:y=h*0.90",
        ])
        res = ff._run([ff.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}:d=1",
                       "-vf", vf, "-frames:v", "1", str(out)])
    return res.returncode == 0 and out.exists()


CREDITS_SEC = 7.0                                      # Länge des Abspanns
TITLE_SEC = 2.8                                        # Filmtitel am Anfang


def _voice_name(voice_id: str) -> str:
    """'de_DE-ramona-low:neutral' → 'Ramona'."""
    parts = (voice_id or "").split(":")[0].split("-")
    return parts[1].replace("_", " ").title() if len(parts) > 1 else (voice_id or "")


def credits_lines(data: dict) -> list[str]:
    """Abspann-Zeilen: jede Figur mit ihrer Stimme (Reihenfolge wie in „Figuren“)."""
    cast = data.get("stimmen", {}).get("besetzung", {})
    out = []
    for f in data.get("figuren", []):
        name = (f.get("name") or "").strip()
        if not name:
            continue
        voice = _voice_name((cast.get(f.get("id"), {}) or {}).get("voice", ""))
        out.append(f"{name}  ·  Stimme: {voice}" if voice else name)
    return out[:9]                                     # mehr passt nicht lesbar auf eine Tafel


def _credits_card(out: Path, w: int, h: int, title: str, lines: list[str]) -> bool:
    """Abspann-Tafel im Studio-Look: Titel, Mitwirkende, wer den Film gemacht hat."""
    if not ff.FFMPEG or not FONT:
        return False
    s = min(w, h) / 1080
    fs = 40 if len(lines) <= 5 else 32
    tlines = textwrap.wrap(title or "Unser Film", 34) or ["Unser Film"]
    if len(tlines) > 2:
        tlines = [tlines[0], tlines[1][:32].rstrip(" ,.;") + " …"]
    tfs = min(fit_size(t, 66, 0.9 * 1920) for t in tlines)          # Maße in 1080p-Einheiten (× s)
    lfs = [min(fs, fit_size(line, fs, 0.9 * 1920)) for line in lines]
    with tempfile.TemporaryDirectory() as td:
        files, fonts = {}, {}
        for k, v in (*((f"t{i}", t) for i, t in enumerate(tlines)), ("m", "MITWIRKENDE"),
                     *((f"l{i}", line) for i, line in enumerate(lines)),
                     ("f", "Gemacht im SchnittWerk-Studio  ·  Mensch + KI-Team"),
                     ("g", "Drehbuch · Regie · Kamera · Stimmen · Musik · Schnitt")):
            fp = Path(td) / f"{k}.txt"
            fp.write_text(v, encoding="utf-8", newline="\n")
            files[k] = _ff_path(fp)
            fonts[k] = font_for(v)
        tfont = font_for(" ".join(tlines))                 # alle Titelzeilen in derselben Schrift
        fonts.update({f"t{i}": tfont for i in range(len(tlines))})
        vf = ",".join([
            "drawbox=x=0:y=0:w=iw:h=ih*0.012:color=0x1ff4ff@0.9:t=fill",
            "drawbox=x=0:y=ih*0.988:w=iw:h=ih*0.012:color=0xff3df2@0.9:t=fill",
            *(f"drawtext=expansion=none:fontfile='{fonts[f't{i}']}':textfile='{files[f't{i}']}':fontcolor=0x1ff4ff:"
              f"fontsize={int(tfs*s)}:y_align=font:x=(w-tw)/2:y=h*{0.10 + i * tfs * 1.35 / 1080 - (len(tlines) - 1) * 0.03:.4f}"
              for i in range(len(tlines))),
            f"drawtext=expansion=none:fontfile='{fonts['m']}':textfile='{files['m']}':fontcolor=0xffd23d:fontsize={int(36*s)}:x=(w-tw)/2:y=h*0.27",
            *(f"drawtext=expansion=none:fontfile='{fonts[f'l{i}']}':textfile='{files[f'l{i}']}':fontcolor=white:fontsize={int(lfs[i]*s)}:y_align=font:"
              f"x=(w-tw)/2:y=h*{0.36 + i * fs * 1.6 / 1080:.4f}" for i in range(len(lines))),
            f"drawtext=expansion=none:fontfile='{fonts['f']}':textfile='{files['f']}':fontcolor=0xff3df2:fontsize={int(32*s)}:x=(w-tw)/2:y=h*0.82",
            f"drawtext=expansion=none:fontfile='{fonts['g']}':textfile='{files['g']}':fontcolor=0x9298c9:fontsize={int(26*s)}:x=(w-tw)/2:y=h*0.89",
        ])
        res = ff._run([ff.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x0b0a1f:s={w}x{h}:d=1",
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


def prune_generated(appmod, cache: dict, prefixes: tuple[str, ...]) -> int:
    """Veraltete, automatisch erzeugte Medien (alte Tafeln/Aufnahmen/Musik) entfernen –
    aber nur, wenn sie in KEINEM Projekt mehr auf der Zeitleiste liegen. Hält die Medienliste sauber."""
    import json
    used: set[str] = set()
    for f in (appmod.ROOT / "projects").glob("*.json"):
        if f.name.endswith(".studio.json"):
            continue
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0                                   # im Zweifel nichts löschen
        used |= {c.get("mediaId") for t in p.get("tracks", []) for c in t.get("clips", [])}
    removed = 0
    for key, mid in list(cache.items()):
        if key.startswith(prefixes) and mid not in used:
            try:
                appmod.delete_media(mid)
                removed += 1
            except HTTPException as exc:
                if exc.status_code == 409:             # Windows: Datei gerade offen (z. B. im Browser-Player)
                    continue                           # → bleibt im Cache, nächstes Mal neuer Versuch
                # 404: schon weg
            del cache[key]
    return removed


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
    scene_times: list[dict] = []
    t = 0.0
    tmpdir = Path(tempfile.mkdtemp(prefix="sw_rough_"))
    from . import voices as voice_mod
    figs_by_id = {f["id"]: f for f in data.get("figuren", [])}
    cast_now = data.get("stimmen", {}).get("besetzung", {})

    def _fresh(rec, z):
        try:
            return rec.get("hash") == voice_mod.line_plan(z, cast_now, figs_by_id)["hash"]
        except Exception:
            return True                     # im Zweifel vorhandene Aufnahme nehmen

    all_media = appmod._load_media()
    known = {m["id"] for m in all_media}

    def scene_shots(sc):
        return [x for x in shots if x.get("szene_id") == sc["id"]] or [
            {"id": f"auto_{sc['id']}", "einstellung": "Totale", "beschreibung": sc.get("handlung", ""), "dauer": 4}]

    def shot_image(shot):
        b = shot.get("bild") or ""
        if not b.startswith("/media/"):
            return None
        name = unquote(Path(b).name)                  # Oberfläche speichert URL-kodiert (Leerzeichen → %20)
        return next((m for m in all_media if m["file"] == name), None)

    def card_key(si, ni, shot):
        src = (f"v3|{w}x{h}|{si}|{ni}|{shot.get('einstellung')}|{shot.get('winkel')}|"
               f"{shot.get('bewegung')}|{shot.get('beschreibung')}")
        return "tafel:" + hashlib.sha1(src.encode()).hexdigest()[:12]

    try:
        # Fehlende Tafeln vorab parallel zeichnen (statt nacheinander – spart viel Zeit)
        todo = {}
        for si, sc in enumerate(scenes, 1):
            for ni, shot in enumerate(scene_shots(sc), 1):
                key = card_key(si, ni, shot)
                if not shot_image(shot) and not (key in cache and cache[key] in known):
                    todo[key] = (tmpdir / f"tafel_s{si}_e{ni}.png", si, ni, shot)
        if todo:
            log(f"Zeichne {len(todo)} Platzhalter-Tafeln 🖌️")
            with ThreadPoolExecutor(max_workers=6) as pool:
                ok = list(pool.map(lambda a: _placeholder(a[0], w, h, a[1], a[2], a[3], PALETTE[(a[1] - 1) % len(PALETTE)]),
                                   todo.values()))
            if not all(ok):
                raise HTTPException(500, "Platzhalter-Bild konnte nicht erzeugt werden (Schriftart/FFmpeg).")

        film_title = (data.get("idee", {}).get("titel") or "").strip()
        if film_title:                                 # Filmtitel groß über dem ersten Bild
            # Platzhalter-Tafel hat in der Mitte Text → Titel dann in die freie Fläche darunter
            on_card = bool(scenes) and not shot_image(scene_shots(scenes[0])[0])
            t_clips.append({"id": uuid.uuid4().hex[:8], "mediaId": None, "start": 0.4, "in": 0, "dur": TITLE_SEC,
                            "text": film_title, "titel": True,
                            "style": {"size": round(h * 0.1), "color": "#ffd23d", "x": 50, "y": 74 if on_card else 42,
                                      "box": True}})
        for si, sc in enumerate(scenes, 1):
            # 1) Stimmen der Szene hintereinander
            lines = [z for z in sc.get("zeilen", []) if z.get("figur_id") and (z.get("text") or "").strip()]
            first_audio = len(a_clips)
            cursor = t + (0.6 + TITLE_SEC if si == 1 and film_title else 0.4)   # erst Titel, dann Dialog
            sub = data.get("untertitel", {})
            sub_lang = sub.get("im_film", "original")
            texts = sub.get("texte", {})
            for z in lines:
                rec = voices.get(z["id"])
                if rec and not _fresh(rec, z):         # Text/Stimme geändert → alte Aufnahme nicht benutzen
                    rec = None
                dur = 0.0
                short = len((z.get("text") or "").strip()) <= 8          # z. B. „Sabz!“, „Grün.“
                if short:
                    cursor += 0.35                                      # kurze Wörter brauchen Luft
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
                shown = (texts.get(z["id"], {}).get(sub_lang) or "").strip() if sub_lang != "original" else ""
                t_clips.append({"id": uuid.uuid4().hex[:8], "mediaId": None, "start": round(cursor, 3), "in": 0,
                                "dur": round(max(dur, 1.2), 3), "text": shown or z["text"], "zeile_id": z["id"],
                                "style": {"size": round(h * 0.045), "color": "#ffffff", "x": 50, "y": 88, "box": True}})
                cursor += dur + (0.6 if short else 0.35)
            voice_len = cursor - t + 0.4 if lines else 0

            # 2) Einstellungen der Szene, Dauer passend zu den Stimmen
            my_shots = scene_shots(sc)
            planned = sum(_num(s.get("dauer")) for s in my_shots)
            scene_len = max(planned, voice_len, 2.0, TITLE_SEC + 0.8 if si == 1 and film_title else 0)
            factor = scene_len / planned if planned else 1
            bounds = [t]
            for shot in my_shots:
                bounds.append(bounds[-1] + _num(shot.get("dauer")) * factor)
            bounds[-1] = t + scene_len                 # Rundungsfehler am Szenenende vermeiden
            speech = [(c["start"], c["start"] + c["dur"]) for c in a_clips[first_audio:]]
            bounds = snap_cuts(bounds, speech)         # Bildwechsel in Sprechpausen statt mitten im Wort
            first_clip = len(v_clips)
            for ni, shot in enumerate(my_shots, 1):
                st, dur = bounds[ni - 1], bounds[ni] - bounds[ni - 1]
                media = shot_image(shot)
                if not media:
                    key = card_key(si, ni, shot)
                    img = todo[key][0] if key in todo else tmpdir / "fehlt.png"
                    media = _as_media(appmod, img, f"Tafel_S{si}_E{ni}.png", cache, key)
                v_clips.append({"id": uuid.uuid4().hex[:8], "mediaId": media["id"], "start": round(st, 3),
                                "in": 0, "dur": round(dur, 3), "volume": 1, "motion": _motion_for(shot, ni)})
            if len(v_clips) > first_clip:              # Szenenwechsel: kurz ab- und wieder aufblenden
                v_clips[first_clip]["fade_in"] = 1.0 if si == 1 else FADE
                v_clips[-1]["fade_out"] = FADE
            scene_times.append({"id": sc["id"], "start": round(t, 3), "dauer": round(scene_len, 3)})
            t += scene_len
            log(f"Szene {si}/{len(scenes)} geschnitten ✓")

        # 3) Abspann: Mitwirkende mit Stimmen, sanft ein- und ausgeblendet
        credits = credits_lines(data)
        ckey = "tafel:" + hashlib.sha1(f"abspann|v2|{w}x{h}|{film_title}|{credits}".encode()).hexdigest()[:12]
        if not (ckey in cache and cache[ckey] in known):
            if not _credits_card(tmpdir / "abspann.png", w, h, film_title, credits):
                raise HTTPException(500, "Abspann-Tafel konnte nicht erzeugt werden (Schriftart/FFmpeg).")
        cmedia = _as_media(appmod, tmpdir / "abspann.png", "Abspann.png", cache, ckey)
        v_clips.append({"id": uuid.uuid4().hex[:8], "mediaId": cmedia["id"], "start": round(t, 3), "in": 0,
                        "dur": CREDITS_SEC, "volume": 1, "motion": "still", "fade_in": 0.6, "fade_out": 1.5,
                        "abspann": True})
        credits_at = {"start": round(t, 3), "dauer": CREDITS_SEC}
        t += CREDITS_SEC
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
    prune_generated(appmod, cache, ("tafel:", "voice:"))

    with studio._lock:
        d = studio.load(pid)
        d["schnitt"] = {**d.get("schnitt", {}), "medien": cache, "laenge": round(t, 2), "szenen": scene_times,
                        "abspann": credits_at}
        studio._set_status(d, "schnitt", "pruefen", req.by)
        studio._log(d, req.by, "schnitt", f"Rohschnitt fertig: {round(t)} Sekunden – schau ihn dir im Schnitt an! 🎬")
        studio._save(pid, d)
    return {"ok": True, "laenge": round(t, 2), "einstellungen": len(v_clips) - 1, "zeilen": len(a_clips)}
