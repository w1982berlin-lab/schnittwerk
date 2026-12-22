"""SchnittWerk – Untertitel: SRT-Dateien je Sprache und Sprache im Film umschalten.

- GET  /api/projects/{pid}/untertitel/{lang}.srt   lang = original | de | en | fa
- POST /api/projects/{pid}/untertitel/anwenden     {lang?, by}  → Texte der Zeitleiste (T1) umstellen,
  ohne den ganzen Rohschnitt neu zu bauen.

Zeiten kommen aus der Zeitleiste (Text-Clips mit `zeile_id`, vom Rohschnitt angelegt);
Texte aus studio.untertitel.texte[zeile_id][lang], sonst Originalzeile aus dem Drehbuch.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from . import studio

router = APIRouter()
LANGS = ("original", "de", "en", "fa")


def _srt_time(t: float) -> str:
    ms = max(0, round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _line_texts(data: dict) -> dict[str, str]:
    """zeilen-id → Originaltext aus dem Drehbuch."""
    return {z["id"]: z.get("text", "") for sc in data.get("drehbuch", {}).get("szenen", [])
            for z in sc.get("zeilen", []) if z.get("id")}


def text_for(data: dict, zeile_id: str | None, lang: str, fallback: str) -> str:
    if not zeile_id:
        return fallback
    if lang != "original":
        t = (data.get("untertitel", {}).get("texte", {}).get(zeile_id, {}).get(lang) or "").strip()
        if t:
            return t
    return (_line_texts(data).get(zeile_id) or fallback).strip()


def _text_clips(project: dict) -> list[dict]:
    clips = [c for t in project["tracks"] if t["kind"] == "text" and not t.get("hidden")
             for c in t["clips"] if ((c.get("text") or "").strip() or c.get("zeile_id")) and not c.get("titel")]
    return sorted(clips, key=lambda c: c["start"])


def build_srt(project: dict, data: dict, lang: str) -> str:
    blocks = []
    for c in _text_clips(project):
        text = text_for(data, c.get("zeile_id"), lang, c.get("text") or "").replace("\r", "")
        if not text.strip():
            continue
        blocks.append(f"{len(blocks) + 1}\n{_srt_time(c['start'])} --> {_srt_time(c['start'] + c['dur'])}\n{text}\n")
    return "\n".join(blocks)


@router.get("/api/projects/{pid}/untertitel/{lang}.srt")
def download_srt(pid: str, lang: str):
    from . import app as appmod
    if lang not in LANGS:
        raise HTTPException(400, "Sprache muss original, de, en oder fa sein.")
    project = appmod.get_project(pid)
    with studio._lock:
        data = studio.load(pid)
    srt = build_srt(project, data, lang)
    if not srt:
        raise HTTPException(400, "Noch keine Untertitel im Film – zuerst den Rohschnitt bauen.")
    name = f"{''.join(ch for ch in project['name'] if ch.isalnum() or ch in ' -_').strip() or 'Film'}_{lang}.srt"
    body = "\ufeff" + srt.replace("\n", "\r\n")          # BOM + CRLF: liest jeder Player (auch Farsi)
    return Response(body.encode("utf-8"), media_type="application/x-subrip; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_quote(name)}"})


def _quote(s: str) -> str:
    from urllib.parse import quote
    return quote(s)


class ApplyRequest(BaseModel):
    lang: str | None = None
    by: str = "Mensch"


@router.post("/api/projects/{pid}/untertitel/anwenden")
def apply_language(pid: str, req: ApplyRequest):
    from . import app as appmod
    if req.lang is not None and req.lang not in LANGS:
        raise HTTPException(400, "Sprache muss original, de, en oder fa sein.")
    project = appmod.get_project(pid)
    with studio._lock:
        data = studio.load(pid)
        if req.lang is not None:
            data.setdefault("untertitel", {})["im_film"] = req.lang
        lang = data.get("untertitel", {}).get("im_film", "original")
        if lang not in LANGS:
            lang = "original"
        changed = 0
        for t in project["tracks"]:
            if t["kind"] != "text":
                continue
            for c in t["clips"]:
                if c.get("zeile_id"):
                    new = text_for(data, c["zeile_id"], lang, c.get("text") or "")
                    if new != c.get("text"):
                        c["text"] = new
                        changed += 1
        appmod.save_project(pid, project)
        names = {"original": "Originalsprache", "de": "Deutsch", "en": "Englisch", "fa": "Farsi"}
        studio._log(data, req.by, "untertitel", f"Untertitel im Film: {names[lang]} ({changed} Zeilen umgestellt) 🌍")
        studio._save(pid, data)
    return {"ok": True, "lang": lang, "changed": changed}
