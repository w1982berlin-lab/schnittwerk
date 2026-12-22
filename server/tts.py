"""Lokale, kostenlose Sprachausgabe (Text-to-Speech) mit Piper.

- Laeuft komplett offline auf der CPU (onnxruntime), kein API-Key.
- Stimmen (ONNX-Modelle) werden bei Bedarf einmalig von Hugging Face
  (rhasspy/piper-voices) nach ``models/tts/`` geladen.
- Sprachen: Deutsch (de), Englisch (en), Farsi/Persisch (fa).

Oeffentliche API:
    list_voices() -> list[dict]
    ensure_voice(voice_id) -> Path
    synthesize(text, voice_id, out_path, speed=1.0, speaker=None) -> dict

Mehrsprecher-Stimmen (z. B. ``de_DE-thorsten_emotional-medium``) koennen mit
``voice_id="de_DE-thorsten_emotional-medium:angry"`` oder ``speaker="angry"``
eine bestimmte Emotion/Sprecher waehlen.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
import unicodedata
import urllib.request
import wave
from pathlib import Path

try:  # piper-tts >= 1.9 heisst das Paket piper_tts
    from piper_tts import PiperVoice, SynthesisConfig
except ImportError:  # aeltere Versionen
    from piper import PiperVoice, SynthesisConfig  # type: ignore

try:
    from .ffmpeg_tools import FFMPEG
except ImportError:  # direkter Aufruf ausserhalb des Pakets
    from ffmpeg_tools import FFMPEG  # type: ignore

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = Path(os.environ.get("SCHNITTWERK_TTS_DIR", ROOT / "models" / "tts"))

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Kuratierte Stimmen. gender: m / f / ?   quality: x_low < low < medium < high
# Alle IDs existieren in rhasspy/piper-voices (geprueft Dez. 2026).
VOICES: list[dict] = [
    # --- Deutsch ---
    {"id": "de_DE-thorsten-high", "name": "Thorsten", "language": "de", "gender": "m", "quality": "high"},
    {"id": "de_DE-thorsten_emotional-medium", "name": "Thorsten (emotional)", "language": "de", "gender": "m", "quality": "medium",
     "speakers": ["neutral", "amused", "angry", "disgusted", "drunk", "sleepy", "surprised", "whisper"]},
    {"id": "de_DE-karlsson-low", "name": "Karlsson", "language": "de", "gender": "m", "quality": "low"},
    {"id": "de_DE-pavoque-low", "name": "Pavoque", "language": "de", "gender": "m", "quality": "low"},
    {"id": "de_DE-kerstin-medium", "name": "Kerstin", "language": "de", "gender": "f", "quality": "medium"},
    {"id": "de_DE-ramona-low", "name": "Ramona", "language": "de", "gender": "f", "quality": "low"},
    {"id": "de_DE-eva_k-x_low", "name": "Eva", "language": "de", "gender": "f", "quality": "x_low"},
    # --- Englisch ---
    {"id": "en_US-ryan-high", "name": "Ryan (US)", "language": "en", "gender": "m", "quality": "high"},
    {"id": "en_US-joe-medium", "name": "Joe (US)", "language": "en", "gender": "m", "quality": "medium"},
    {"id": "en_GB-alan-medium", "name": "Alan (UK)", "language": "en", "gender": "m", "quality": "medium"},
    {"id": "en_GB-northern_english_male-medium", "name": "Northern English (UK)", "language": "en", "gender": "m", "quality": "medium"},
    {"id": "en_US-lessac-high", "name": "Lessac (US)", "language": "en", "gender": "f", "quality": "high"},
    {"id": "en_US-amy-medium", "name": "Amy (US)", "language": "en", "gender": "f", "quality": "medium"},
    {"id": "en_GB-cori-high", "name": "Cori (UK)", "language": "en", "gender": "f", "quality": "high"},
    {"id": "en_GB-alba-medium", "name": "Alba (UK)", "language": "en", "gender": "f", "quality": "medium"},
    # --- Farsi / Persisch (alle verfuegbaren) ---
    {"id": "fa_IR-amir-medium", "name": "Amir", "language": "fa", "gender": "m", "quality": "medium"},
    {"id": "fa_IR-gyro-medium", "name": "Gyro", "language": "fa", "gender": "m", "quality": "medium"},
    {"id": "fa_IR-ganji-medium", "name": "Ganji", "language": "fa", "gender": "m", "quality": "medium"},
    {"id": "fa_IR-ganji_adabi-medium", "name": "Ganji (literarisch)", "language": "fa", "gender": "m", "quality": "medium"},
    {"id": "fa_IR-reza_ibrahim-medium", "name": "Reza Ibrahim", "language": "fa", "gender": "m", "quality": "medium"},
    {"id": "fa_IR-magnoliasis-medium", "name": "Magnoliasis", "language": "fa", "gender": "f", "quality": "medium",
     "note": "Datensatz ohne Lizenz - nur privat verwenden"},
]
_BY_ID = {v["id"]: v for v in VOICES}

_cache: dict[str, PiperVoice] = {}
_cache_lock = threading.Lock()
_download_lock = threading.Lock()
_synth_locks: dict[str, threading.Lock] = {}


# ---------------------------------------------------------------- Hilfen ---

def _split_id(voice_id: str) -> tuple[str, str | None]:
    """'de_DE-thorsten_emotional-medium:angry' -> (id, 'angry')."""
    if ":" in voice_id:
        base, spk = voice_id.split(":", 1)
        return base, (spk or None)
    return voice_id, None


def _model_paths(voice_id: str) -> tuple[Path, Path]:
    onnx = MODELS_DIR / f"{voice_id}.onnx"
    return onnx, Path(f"{onnx}.json")


def _remote_path(voice_id: str) -> str:
    # z. B. de_DE-thorsten-high -> de/de_DE/thorsten/high/de_DE-thorsten-high
    locale, rest = voice_id.split("-", 1)
    name, quality = rest.rsplit("-", 1)
    family = locale.split("_")[0]
    return f"{family}/{locale}/{name}/{quality}/{voice_id}"


def is_installed(voice_id: str) -> bool:
    onnx, cfg = _model_paths(_split_id(voice_id)[0])
    return onnx.is_file() and cfg.is_file()


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=dest.name, suffix=".part")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SchnittWerk-TTS"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            expected = int(resp.headers.get("Content-Length") or 0)
            got = 0
            with open(tmp, "wb") as fh:
                while True:
                    block = resp.read(1 << 20)
                    if not block:
                        break
                    fh.write(block)
                    got += len(block)
        if expected and got != expected:
            raise RuntimeError(f"Download unvollstaendig: {url} ({got}/{expected} Bytes)")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


# ------------------------------------------------------------ Public API ---

def list_voices() -> list[dict]:
    """Alle kuratierten Stimmen inkl. Installationsstatus."""
    out = []
    for v in VOICES:
        item = {k: (list(val) if isinstance(val, list) else val) for k, val in v.items()}
        item["installed"] = is_installed(v["id"])
        out.append(item)
    return out


def ensure_voice(voice_id: str) -> Path:
    """Laedt das Stimmmodell bei Bedarf herunter. Gibt den .onnx-Pfad zurueck."""
    base, _ = _split_id(voice_id)
    if base not in _BY_ID and "-" not in base:
        raise ValueError(f"Unbekannte Stimme: {voice_id}")
    onnx, cfg = _model_paths(base)
    if onnx.is_file() and cfg.is_file():
        return onnx
    with _download_lock:
        if onnx.is_file() and cfg.is_file():
            return onnx
        remote = f"{HF_BASE}/{_remote_path(base)}"
        try:
            _download(f"{remote}.onnx.json?download=true", cfg)
            _download(f"{remote}.onnx?download=true", onnx)
        except Exception as exc:
            cfg.unlink(missing_ok=True)
            raise RuntimeError(f"Stimme '{base}' konnte nicht geladen werden: {exc}") from exc
    return onnx


def _fix_old_phoneme_maps(voice: PiperVoice) -> None:
    """Aeltere Modelle (Piper 0.2) kennen z. B. 'ç' nur als ein Zeichen.

    piper-tts >= 1.9 zerlegt Phoneme per NFD in 'c' + U+0327 - das U+0327
    fehlt dann im Modell und das deutsche 'ich' klingt wie 'ik'. Hier werden
    solche Paare wieder zusammengesetzt, wenn das Modell sie nur so kennt.
    """
    id_map = voice.config.phoneme_id_map or {}
    original = voice.phonemize

    def phonemize(text: str) -> list[list[str]]:
        fixed = []
        for sentence in original(text):
            out: list[str] = []
            for ph in sentence:
                if out and ph not in id_map and unicodedata.combining(ph):
                    merged = unicodedata.normalize("NFC", out[-1] + ph)
                    if merged in id_map:
                        out[-1] = merged
                        continue
                out.append(ph)
            fixed.append(out)
        return fixed

    voice.phonemize = phonemize  # type: ignore[method-assign]


def _load(voice_id: str) -> PiperVoice:
    with _cache_lock:
        voice = _cache.get(voice_id)
        if voice is None:
            onnx = ensure_voice(voice_id)
            voice = PiperVoice.load(onnx, download_dir=MODELS_DIR)
            _fix_old_phoneme_maps(voice)
            _cache[voice_id] = voice
            _synth_locks[voice_id] = threading.Lock()
        return voice


def _speaker_id(voice: PiperVoice, speaker: str | int | None) -> int | None:
    if speaker is None or voice.config.num_speakers <= 1:
        return None
    if isinstance(speaker, int) or str(speaker).isdigit():
        return int(speaker)
    id_map = voice.config.speaker_id_map or {}
    if speaker not in id_map:
        raise ValueError(f"Sprecher '{speaker}' nicht vorhanden. Verfuegbar: {', '.join(id_map)}")
    return id_map[speaker]


def synthesize(text: str, voice_id: str, out_path: Path, speed: float = 1.0,
               speaker: str | int | None = None, sentence_pause: float = 0.25) -> dict:
    """Spricht ``text`` mit der Stimme ``voice_id`` und schreibt ``out_path``.

    - ``speed``: 1.0 normal, >1 schneller, <1 langsamer (0.5 - 2.0).
    - Endung .wav wird direkt geschrieben, andere (.mp3, .m4a, .ogg ...)
      werden per FFmpeg konvertiert.
    Rueckgabe: ``{"path": str, "duration": float, "voice": id, "seconds": Rechenzeit}``
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("Kein Text zum Sprechen.")
    base, spk_from_id = _split_id(voice_id)
    speaker = speaker if speaker is not None else spk_from_id
    meta = _BY_ID.get(base, {})
    if speaker is None and meta.get("speakers"):
        speaker = meta["speakers"][0]  # z. B. "neutral" statt Modell-Standard "amused"
    if meta.get("language") in ("de", "en") and any("\u0600" <= ch <= "\u06ff" for ch in text):
        raise ValueError(f"Text in arabischer/persischer Schrift passt nicht zur Stimme '{base}' "
                         "- bitte eine fa_IR-Stimme waehlen.")
    speed = max(0.5, min(2.0, float(speed or 1.0)))

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    voice = _load(base)
    cfg = SynthesisConfig(
        speaker_id=_speaker_id(voice, speaker),
        length_scale=(voice.config.length_scale or 1.0) / speed,
        sentence_silence=max(0.0, sentence_pause),
    )

    is_wav = out_path.suffix.lower() == ".wav"
    # immer erst in eine Zwischendatei – bei Abbruch bleibt keine kaputte Datei unter dem Zielnamen liegen
    wav_path = out_path.with_name(out_path.stem + f".{os.getpid()}-{threading.get_ident()}.tts-tmp.wav")
    part_path = out_path.with_name(out_path.stem + f".{os.getpid()}-{threading.get_ident()}.part{out_path.suffix}")
    try:
        with _synth_locks[base]:  # onnx-Session pro Stimme nacheinander nutzen
            with wave.open(str(wav_path), "wb") as wf:
                voice.synthesize_wav(text, wf, syn_config=cfg)
        with wave.open(str(wav_path), "rb") as wf:
            duration = wf.getnframes() / float(wf.getframerate() or 1)

        if not is_wav:
            if not FFMPEG:
                raise RuntimeError("FFmpeg wurde nicht gefunden - nur .wav moeglich.")
            res = subprocess.run(
                [FFMPEG, "-y", "-v", "error", "-i", str(wav_path), str(part_path)],
                capture_output=True, timeout=120, creationflags=_NO_WINDOW,
            )
            if res.returncode != 0:
                raise RuntimeError("FFmpeg-Konvertierung fehlgeschlagen: "
                                   + res.stderr.decode("utf-8", "replace")[-400:])
            part_path.replace(out_path)
        else:
            wav_path.replace(out_path)
    finally:
        wav_path.unlink(missing_ok=True)
        part_path.unlink(missing_ok=True)

    return {
        "path": str(out_path),
        "duration": round(duration, 3),
        "voice": base,
        "speaker": speaker,
        "seconds": round(time.perf_counter() - t0, 3),
    }


def voices_by_language(language: str) -> list[dict]:
    """Bequemlichkeit: Stimmen einer Sprache ('de' | 'en' | 'fa')."""
    return [v for v in list_voices() if v["language"] == language]


if __name__ == "__main__":  # kleiner Selbsttest: python -m server.tts
    import sys

    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "sw-tts"
    samples = {
        "de": ("de_DE-thorsten-high", "Guten Abend. Ich habe lange auf dich gewartet."),
        "en": ("en_US-ryan-high", "Good evening. I have been waiting for you for a long time."),
        "fa": ("fa_IR-amir-medium", "عصر بخیر. مدت زیادی منتظرت بودم."),
    }
    for lang, (vid, txt) in samples.items():
        print(lang, synthesize(txt, vid, target / f"{lang}.wav"))
