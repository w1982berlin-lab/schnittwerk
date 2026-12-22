"""SchnittWerk – lokaler Server.

Verwaltet Medien (Import, Analyse, Vorschaubilder, Wellenformen) und Projekte.
Alle Funktionen sind als REST-API erreichbar, damit auch KI-Agenten
(z. B. Claude Code) Projekte lesen und bearbeiten können.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ffmpeg_tools as ff
from . import studio
from . import voices
from . import roughcut
from . import export
from . import subtitles
from . import oneclick
from . import music
from . import poster
from . import filmcheck
from .fsutil import replace_retry

ROOT = Path(__file__).resolve().parent.parent
MEDIA_DIR = ROOT / "media"
THUMB_DIR = ROOT / "cache" / "thumbs"
PREVIEW_DIR = ROOT / "cache" / "preview"
PROJECT_DIR = ROOT / "projects"
WEB_DIR = ROOT / "web"
MEDIA_INDEX = MEDIA_DIR / "index.json"

for d in (MEDIA_DIR, THUMB_DIR, PREVIEW_DIR, PROJECT_DIR):
    d.mkdir(parents=True, exist_ok=True)

_lock = threading.Lock()

@asynccontextmanager
async def _lifespan(_app):
    # Beim Start fehlende Vorschau-Dateien im Hintergrund nachholen
    threading.Thread(target=_resume_previews, daemon=True).start()
    yield


app = FastAPI(title="SchnittWerk", version="0.2.0", lifespan=_lifespan)


@app.middleware("http")
async def _no_stale_ui(request, call_next):
    """Oberfläche (HTML/JS/CSS) immer frisch prüfen – sonst sieht man nach Updates alte Bildschirme."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response
app.include_router(studio.router)
app.include_router(voices.router)
app.include_router(roughcut.router)
app.include_router(export.router)
app.include_router(subtitles.router)
app.include_router(oneclick.router)
app.include_router(music.router)
app.include_router(poster.router)
app.include_router(filmcheck.router)


# ---------------------------------------------------------------- Hilfen

def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    replace_retry(tmp, path)


def _safe_name(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^\w.\- ()äöüÄÖÜß]", "_", name).strip() or "datei"
    return name[:120]


def _load_media() -> list[dict]:
    return _read_json(MEDIA_INDEX, [])


def _save_media(items: list[dict]) -> None:
    _write_json(MEDIA_INDEX, items)


def _register_file(path: Path, original_name: str) -> dict:
    """Analysiert eine Datei im Medienordner und nimmt sie in den Index auf."""
    info = ff.probe(path)
    if info["kind"] == "unknown":
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"Dateityp wird nicht unterstützt: {original_name}")

    media_id = path.stem.split("__", 1)[0]
    item = {
        "id": media_id,
        "name": original_name,
        "file": path.name,
        "size": path.stat().st_size,
        "added": time.time(),
        **info,
        "thumb": None,
        "wave": None,
        "preview": None,
        "preview_status": "pending" if ff.needs_preview(info) else "none",
    }
    thumb = THUMB_DIR / f"{media_id}.jpg"
    if info["kind"] in ("video", "image") and ff.make_thumbnail(path, thumb, info):
        item["thumb"] = f"/thumbs/{thumb.name}"
    if info.get("has_audio"):
        wave = THUMB_DIR / f"{media_id}_wave.png"
        if ff.make_waveform(path, wave):
            item["wave"] = f"/thumbs/{wave.name}"

    with _lock:
        items = _load_media()
        items.append(item)
        _save_media(items)
    if item["preview_status"] == "pending":
        _start_preview(item)
    return item


def _update_media(media_id: str, **changes) -> None:
    with _lock:
        items = _load_media()
        for m in items:
            if m["id"] == media_id:
                m.update(changes)
        _save_media(items)


def _start_preview(item: dict) -> None:
    """Erstellt die Vorschau-Datei in einem Hintergrund-Thread."""
    def work():
        src = MEDIA_DIR / item["file"]
        ext = ".m4a" if item["kind"] == "audio" else ".mp4"
        dst = PREVIEW_DIR / f"{item['id']}{ext}"
        ok = ff.make_preview(src, dst, item)
        _update_media(item["id"], preview=f"/preview/{dst.name}" if ok else None,
                      preview_status="ready" if ok else "failed")
    threading.Thread(target=work, daemon=True).start()


def _resume_previews() -> None:
    """Beim Start: fehlende Vorschau-Dateien (z. B. nach Abbruch) nachholen."""
    for m in _load_media():
        if m.get("kind") in ("video", "audio") and "vcodec" not in m:
            extra = ff.probe(MEDIA_DIR / m["file"])
            codecs = {k: extra.get(k, "") for k in ("vcodec", "acodec", "container")}
            m.update(codecs)
            _update_media(m["id"], **codecs)
        status = m.get("preview_status")
        preview_file = PREVIEW_DIR / Path(m.get("preview") or "fehlt").name
        lost = status == "ready" and not preview_file.is_file()
        if status in (None, "pending") or lost:
            if ff.needs_preview(m):
                _update_media(m["id"], preview=None, preview_status="pending")
                _start_preview(m)
            else:
                _update_media(m["id"], preview=None, preview_status="none")


# ---------------------------------------------------------------- Medien

@app.get("/api/status")
def status():
    return {"app": "SchnittWerk", "version": app.version, "ffmpeg": ff.FFMPEG is not None}


@app.get("/api/media")
def list_media():
    return _load_media()


@app.post("/api/media")
def upload_media(file: UploadFile):
    original = _safe_name(file.filename or "datei")
    media_id = uuid.uuid4().hex[:10]
    target = MEDIA_DIR / f"{media_id}__{original}"
    with target.open("wb") as out:
        shutil.copyfileobj(file.file, out, length=4 * 1024 * 1024)
    return _register_file(target, original)


class ImportRequest(BaseModel):
    path: str


@app.post("/api/media/import")
def import_media(req: ImportRequest):
    """Importiert eine Datei direkt von der Festplatte (für KI-Agenten)."""
    src = Path(req.path).expanduser()
    if not src.is_file():
        raise HTTPException(404, f"Datei nicht gefunden: {src}")
    original = _safe_name(src.name)
    media_id = uuid.uuid4().hex[:10]
    target = MEDIA_DIR / f"{media_id}__{original}"
    shutil.copy2(src, target)
    return _register_file(target, original)


@app.delete("/api/media/{media_id}")
def delete_media(media_id: str):
    with _lock:
        items = _load_media()
        item = next((m for m in items if m["id"] == media_id), None)
        if not item:
            raise HTTPException(404, "Medium nicht gefunden")
        path = MEDIA_DIR / item["file"]
        for i in range(20):                            # Windows: Datei evtl. kurz offen (Player, Vorschau) → warten
            try:
                path.unlink(missing_ok=True)
                break
            except PermissionError:
                if i == 19:
                    raise HTTPException(409, "Die Datei ist gerade geöffnet (z. B. im Player) – später nochmal versuchen.")
                time.sleep(0.05)
        items.remove(item)                             # erst nach dem Löschen austragen → keine verwaisten Dateien
        _save_media(items)
    for folder in (THUMB_DIR, PREVIEW_DIR):
        for p in folder.glob(f"{media_id}*"):
            p.unlink(missing_ok=True)
    return {"ok": True}


@app.get("/preview/{file_name}")
def serve_preview(file_name: str):
    path = (PREVIEW_DIR / file_name).resolve()
    if path.parent != PREVIEW_DIR.resolve() or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@app.get("/media/{file_name}")
def serve_media(file_name: str):
    path = (MEDIA_DIR / file_name).resolve()
    if path.parent != MEDIA_DIR.resolve() or not path.is_file() or path.name == "index.json":
        raise HTTPException(404)
    return FileResponse(path)  # unterstützt Range-Anfragen (Spulen im Video)


# ---------------------------------------------------------------- Projekte

FORMATS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}


def _new_project(name: str, fmt: str) -> dict:
    w, h = FORMATS.get(fmt, FORMATS["16:9"])
    def track(tid, kind, label):
        return {"id": tid, "kind": kind, "name": label, "muted": False, "hidden": False, "clips": []}
    return {
        "id": uuid.uuid4().hex[:10],
        "name": name,
        "format": fmt if fmt in FORMATS else "16:9",
        "width": w,
        "height": h,
        "fps": 30,
        "version": 1,
        "created": time.time(),
        "modified": time.time(),
        "tracks": [
            track("T1", "text", "Text 1"),
            track("V2", "video", "Video 2"),
            track("V1", "video", "Video 1"),
            track("A1", "audio", "Audio 1"),
            track("A2", "audio", "Audio 2"),
        ],
    }


def _project_path(project_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{10}", project_id):
        raise HTTPException(400, "Ungültige Projekt-ID")
    return PROJECT_DIR / f"{project_id}.json"


@app.get("/api/projects")
def list_projects():
    out = []
    for p in PROJECT_DIR.glob("*.json"):
        if p.name.endswith(".studio.json"):
            continue
        data = _read_json(p, None)
        if data:
            out.append({k: data.get(k) for k in ("id", "name", "format", "modified")})
    return sorted(out, key=lambda x: x.get("modified") or 0, reverse=True)


class NewProject(BaseModel):
    name: str = "Neues Projekt"
    format: str = "16:9"


@app.post("/api/projects")
def create_project(req: NewProject):
    project = _new_project(req.name.strip() or "Neues Projekt", req.format)
    _write_json(_project_path(project["id"]), project)
    return project


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    path = _project_path(project_id)
    data = _read_json(path, None)
    if data is None:
        raise HTTPException(404, "Projekt nicht gefunden")
    return data


@app.put("/api/projects/{project_id}")
def save_project(project_id: str, project: dict):
    path = _project_path(project_id)
    if not path.exists():
        raise HTTPException(404, "Projekt nicht gefunden")
    with _lock:
        current = _read_json(path, {})
        cur_v = int(current.get("version", 0))
        if "version" in project and int(project.get("version") or 0) != cur_v:
            # Jemand (Team/Agent) hat inzwischen gespeichert → nicht still überschreiben
            raise HTTPException(409, "Der Schnitt wurde inzwischen vom Team geändert – bitte neu laden.")
        project["id"] = project_id
        project["version"] = cur_v + 1
        project["modified"] = time.time()
        _write_json(path, project)
    return {"ok": True, "version": project["version"]}


@app.get("/api/projects/{project_id}/version")
def project_version(project_id: str):
    path = _project_path(project_id)
    if not path.exists():
        raise HTTPException(404, "Projekt nicht gefunden")
    return {"version": int(_read_json(path, {}).get("version", 0))}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    _project_path(project_id).unlink(missing_ok=True)
    (PROJECT_DIR / f"{project_id}.studio.json").unlink(missing_ok=True)
    (PROJECT_DIR / f"{project_id}.studio.verlauf").unlink(missing_ok=True)
    return {"ok": True}


# ---------------------------------------------------------------- Oberfläche

app.mount("/thumbs", StaticFiles(directory=THUMB_DIR), name="thumbs")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.exception_handler(Exception)
def on_error(_request, exc):  # verständliche Fehlermeldung statt Absturz
    return JSONResponse({"detail": f"Interner Fehler: {exc}"}, status_code=500)
