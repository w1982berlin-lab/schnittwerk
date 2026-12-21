"""Hilfsfunktionen rund um FFmpeg / FFprobe."""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _find(tool: str) -> str | None:
    """Sucht ffmpeg/ffprobe im PATH und im winget-Installationsordner."""
    found = shutil.which(tool)
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local, "Microsoft", "WinGet", "Links", f"{tool}.exe"),
        os.path.join(local, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin", f"{tool}.exe"),
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return None


FFMPEG = _find("ffmpeg")
FFPROBE = _find("ffprobe")


def _run(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW
    )


def probe(path: Path) -> dict:
    """Liest Typ, Dauer, Auflösung usw. einer Mediendatei."""
    info = {"kind": "unknown", "duration": 0.0, "width": 0, "height": 0,
            "fps": 0.0, "has_audio": False, "has_video": False}
    if not FFPROBE:
        raise RuntimeError("FFprobe wurde nicht gefunden – bitte FFmpeg installieren.")
    res = _run([FFPROBE, "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(path)], timeout=60)
    if res.returncode != 0:
        return info
    data = json.loads(res.stdout or b"{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float(fmt.get("duration") or 0)
    except ValueError:
        duration = 0.0

    is_image = path.suffix.lower() in IMAGE_EXT or (
        video is not None and duration <= 0.05 and audio is None)

    if video is not None:
        info["width"] = int(video.get("width") or 0)
        info["height"] = int(video.get("height") or 0)
        rotation = _rotation(video)
        if rotation in (90, 270):
            info["width"], info["height"] = info["height"], info["width"]
        try:
            num, den = (video.get("avg_frame_rate") or "0/1").split("/")
            info["fps"] = round(float(num) / float(den), 3) if float(den) else 0.0
        except (ValueError, ZeroDivisionError):
            pass

    info["vcodec"] = (video or {}).get("codec_name", "")
    info["acodec"] = (audio or {}).get("codec_name", "")
    info["container"] = fmt.get("format_name", "")

    if is_image and video is not None:
        info.update(kind="image", duration=0.0, has_video=True)
    elif video is not None:
        info.update(kind="video", duration=duration, has_video=True, has_audio=audio is not None)
    elif audio is not None:
        info.update(kind="audio", duration=duration, has_audio=True)
    return info


def _rotation(stream: dict) -> int:
    rot = stream.get("tags", {}).get("rotate")
    if rot is None:
        for sd in stream.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = sd["rotation"]
    try:
        return abs(int(float(rot))) % 360 if rot is not None else 0
    except ValueError:
        return 0


def make_thumbnail(src: Path, dst: Path, info: dict) -> bool:
    if not FFMPEG:
        return False
    seek = []
    if info["kind"] == "video" and info["duration"] > 2:
        seek = ["-ss", f"{min(1.0, info['duration'] * 0.1):.2f}"]
    res = _run([FFMPEG, "-y", "-v", "error", *seek, "-i", str(src),
                "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", str(dst)])
    return res.returncode == 0 and dst.exists()


BROWSER_VCODECS = {"h264"}
BROWSER_ACODECS = {"", "aac", "mp3"}
BROWSER_AUDIO = {"mp3", "aac", "vorbis", "opus", "flac", "pcm_s16le", "pcm_s24le", "pcm_f32le"}


def needs_preview(info: dict) -> bool:
    if info["kind"] == "video":
        return True  # mindestens Umsortieren (faststart) für flüssiges Spulen
    if info["kind"] == "audio":
        return info.get("acodec", "") not in BROWSER_AUDIO
    return False


def make_preview(src: Path, dst: Path, info: dict) -> bool:
    """Erstellt eine browserfreundliche Vorschau-Datei.

    Passende H.264-Videos werden nur umsortiert (Sekunden), alles andere wird
    in ein leichtes H.264-Proxy (max. 720p) umgewandelt. Der Export nutzt
    immer das Original.
    """
    if not FFMPEG:
        return False
    tmp = dst.with_name(dst.stem + ".part" + dst.suffix)
    if info["kind"] == "audio":
        args = [FFMPEG, "-y", "-v", "error", "-i", str(src), "-vn", "-c:a", "aac", "-b:a", "192k", str(tmp)]
    elif (info.get("vcodec") in BROWSER_VCODECS and info.get("acodec", "") in BROWSER_ACODECS
          and ("mp4" in info.get("container", "") or "mov" in info.get("container", ""))):
        args = [FFMPEG, "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                "-c", "copy", "-movflags", "+faststart", str(tmp)]
    else:
        args = [FFMPEG, "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                "-vf", "scale='min(1280,iw)':-2", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "24", "-g", "30", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(tmp)]
    res = _run(args, timeout=6 * 3600)
    if res.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(dst)
    return True


def make_waveform(src: Path, dst: Path) -> bool:
    if not FFMPEG:
        return False
    res = _run([FFMPEG, "-y", "-v", "error", "-i", str(src),
                "-filter_complex",
                "aformat=channel_layouts=mono,showwavespic=s=1600x120:colors=#7ee0c3",
                "-frames:v", "1", str(dst)], timeout=300)
    return res.returncode == 0 and dst.exists()
