"""SchnittWerk – Abteilung Musik (Komponist): Filmmusik offline erzeugen, ohne Kosten.

Pro Szene eine Stimmung (fröhlich, ruhig, traurig, spannend, magisch, keine). Daraus entsteht
ein Musikstück passend zur Szenenlänge – weiche Flächen (Pad), Bass und eine Glocken-Melodie,
mit sanften Übergängen zwischen den Szenen. Die Musik landet auf Spur A2; der Export senkt sie
automatisch ab, solange gesprochen wird (Ducking).

- POST /api/projects/{pid}/studio/musik/komponieren  {by}
- POST /api/projects/{pid}/studio/musik/eigene        {media_id, by}  (eigene Musik auf A2 legen)
"""

from __future__ import annotations

import hashlib
import re
import wave
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import ffmpeg_tools as ff
from . import studio

ROOT = Path(__file__).resolve().parent.parent
MUSIC_CACHE = ROOT / "cache" / "musik"
SR = 44100
VERSION = "m2"

router = APIRouter()

# Stimmung → Akkordfolge (MIDI-Grundtöne + Akkordtyp), Tempo, Takte je Akkord, Melodie-Dichte
MOODS = {
    "froehlich": {"name": "Fröhlich", "chords": [(60, "maj"), (67, "maj"), (69, "min"), (65, "maj")],
                  "bpm": 104, "bars": 1, "arp": 2, "bell": 0.55, "pad": 0.5, "bass": 0.5},
    "ruhig":     {"name": "Ruhig", "chords": [(65, "maj7"), (70, "maj7"), (62, "min7"), (67, "sus")],
                  "bpm": 72, "bars": 2, "arp": 1, "bell": 0.35, "pad": 0.7, "bass": 0.35},
    "traurig":   {"name": "Traurig", "chords": [(57, "min"), (65, "maj"), (60, "maj"), (64, "min")],
                  "bpm": 64, "bars": 2, "arp": 0.5, "bell": 0.3, "pad": 0.75, "bass": 0.35},
    "spannend":  {"name": "Spannend", "chords": [(62, "min"), (62, "min"), (58, "maj"), (57, "maj")],
                  "bpm": 96, "bars": 1, "arp": 0, "bell": 0.0, "pad": 0.55, "bass": 0.8, "pulse": True},
    "magisch":   {"name": "Magisch", "chords": [(64, "add9"), (66, "maj"), (61, "min7"), (69, "maj7")],
                  "bpm": 80, "bars": 2, "arp": 2, "bell": 0.6, "pad": 0.6, "bass": 0.3},
    "keine":     {"name": "Keine Musik"},
}
CHORD = {"maj": [0, 4, 7], "min": [0, 3, 7], "maj7": [0, 4, 7, 11], "min7": [0, 3, 7, 10],
         "sus": [0, 5, 7], "add9": [0, 4, 7, 14]}

KEYWORDS = [   # Stimmung aus Szenen-Text raten (Komponist/Mensch kann es überschreiben)
    ("traurig", ("traurig", "weint", "tränen", "schluchz", "kaputt", "allein", "einsam", "verloren", "grau", "regen", "vermisst")),
    ("spannend", ("angst", "dunkel", "gefahr", "schleich", "plötzlich", "verfolg", "nacht", "sturm", "rennt")),
    ("magisch", ("wunder", "zauber", "staun", "keim", "leuchtet", "glitzer", "geheimnis", "traum")),
    ("froehlich", ("lacht", "freude", "fröhlich", "strahlt", "glück", "jubel", "spielt", "feiern", "umarm")),
]


def guess_mood(scene: dict) -> str:
    text = f"{scene.get('titel', '')} {scene.get('handlung', '')}".lower()
    best, best_n = "ruhig", 0
    for mood, words in KEYWORDS:
        n = sum(text.count(w) for w in words)
        if n > best_n:
            best, best_n = mood, n
    return best


# Geräusche / Atmo je Szene (offline aus gefiltertem Rauschen)
ATMOS = {"regen": "Regen", "wind": "Wind", "stadt": "Stadt", "keine": "Keine"}
# Wortanfänge (\b…): „Regentropfen“, „verregnet“ ja – „aufregend“, „verschwindet“, „Autor“ nein
ATMO_WORDS = [("regen", r"\b(regen|regne|verregn|tropfen|nass|pfütze|rain)"),
              ("wind", r"\b(wind(?!el)|stürm|sturm|böe|weht|wehen\b)"),
              ("stadt", r"\b(straße|strasse|stadt|verkehr|autos?\b|hupe|markt|bahnhof|innenstadt)")]


def guess_atmo(scene: dict) -> str:
    import re
    text = f"{scene.get('titel', '')} {scene.get('handlung', '')}".lower()
    for kind, pattern in ATMO_WORDS:
        if re.search(pattern, text):
            return kind
    return "keine"


def _colored_noise(n: int, rng: np.random.Generator, slope: float, lo: float, hi: float) -> np.ndarray:
    """Rauschen mit Spektrum 1/f^slope, nur zwischen lo und hi Hz (per FFT geformt)."""
    m = 1 << max(1, (n - 1).bit_length())              # Zweierpotenz → schnelle FFT
    spec = np.fft.rfft(rng.standard_normal(m))
    f = np.fft.rfftfreq(m, 1 / SR)
    shape = np.where((f >= lo) & (f <= hi), 1.0 / np.maximum(f, 1.0) ** (slope / 2), 0.0)
    out = np.fft.irfft(spec * shape, m)[:n]
    return out / (np.max(np.abs(out)) or 1.0)


def _slow_lfo(n: int, rng: np.random.Generator, speed: float) -> np.ndarray:
    t = np.arange(n) / SR
    lfo = sum(np.sin(2 * np.pi * speed * k * t + rng.uniform(0, 6.28)) / k for k in (1, 2.3, 3.7))
    return (lfo - lfo.min()) / ((lfo.max() - lfo.min()) or 1.0)


def atmo_scene(kind: str, seconds: float, seed: int) -> np.ndarray:
    n = max(1, int(seconds * SR))
    if kind not in ATMOS or kind == "keine":
        return np.zeros((n, 2))
    rng = np.random.default_rng(seed)
    chans = []
    for _ in range(2):                                   # zwei unabhängige Kanäle = breiter Raum
        if kind == "regen":
            x = 0.7 * _colored_noise(n, rng, 0.6, 400, 9000)
            drops = np.zeros(n)                          # einzelne Tropfen
            for pos in rng.integers(0, n, int(seconds * 18)):
                ln = min(int(0.03 * SR), n - pos)
                t = np.arange(ln) / SR
                drops[pos:pos + ln] += np.sin(2 * np.pi * rng.uniform(1800, 4500) * t) * np.exp(-t * 160) * rng.uniform(0.1, 0.4)
            x = x + drops
        elif kind == "wind":
            x = _colored_noise(n, rng, 1.6, 60, 900) * (0.25 + 0.75 * _slow_lfo(n, rng, 0.07))
        else:                                            # stadt: tiefes Rauschen + leises Brummen
            x = 0.8 * _colored_noise(n, rng, 1.2, 40, 350) + 0.2 * _colored_noise(n, rng, 0.8, 300, 2500) * _slow_lfo(n, rng, 0.05)
        chans.append(x)
    return np.stack(chans, axis=1) / 1.2


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _env(n: int, attack: float, release: float) -> np.ndarray:
    e = np.ones(n)
    a, r = min(n // 2, int(attack * SR)), min(n // 2, int(release * SR))
    if a:
        e[:a] = np.linspace(0, 1, a) ** 2
    if r:
        e[-r:] *= np.linspace(1, 0, r) ** 2
    return e


def _xfade_env(n: int, fade_in: int, fade_out: int) -> np.ndarray:
    """Gleichleistungs-Überblendung (sin²+cos²=1): benachbarte Akkorde ergeben keine Lautstärke-Lücke."""
    e = np.ones(n)
    a, r = min(n, fade_in), min(n, fade_out)
    if a:
        e[:a] = np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    if r:
        e[-r:] *= np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return e


def _pad_note(freq: float, n: int, rng: np.random.Generator) -> np.ndarray:
    """Weiche Fläche: drei leicht verstimmte Stimmen, Obertöne sanft abfallend (kein Filter nötig)."""
    t = np.arange(n) / SR
    out = np.zeros(n)
    for det in (-0.0018, 0.0, 0.0021):
        f = freq * (1 + det)
        ph = rng.uniform(0, 2 * np.pi)
        for k in range(1, 7):
            out += np.sin(2 * np.pi * f * k * t + ph * k) / k ** 1.8
    vib = 1 + 0.08 * np.sin(2 * np.pi * rng.uniform(0.15, 0.3) * t)      # langsames Atmen
    return out * vib / 3


def _bell(freq: float, n: int) -> np.ndarray:
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 2.0 * t) + 0.12 * np.sin(2 * np.pi * freq * 3.01 * t)
    return tone * np.exp(-t * 2.2) * _env(n, 0.004, 0.05)


def _bass(freq: float, n: int, pulse: bool, beat: int) -> np.ndarray:
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * freq * 2 * t)
    if pulse and beat:                                   # pochender Bass für Spannung
        step = beat // 2
        gate = np.zeros(n)
        for s in range(0, n, step):
            m = min(step, n - s)
            gate[s:s + m] = np.exp(-np.arange(m) / SR * 7)
        return tone * gate
    return tone


def compose_scene(mood: str, seconds: float, seed: int) -> np.ndarray:
    """Stereo-Musik (n×2) für eine Szene."""
    n = max(1, int(seconds * SR))
    if mood not in MOODS or mood == "keine":
        return np.zeros((n, 2))
    m = MOODS[mood]
    rng = np.random.default_rng(seed)
    beat = int(SR * 60 / m["bpm"])
    chord_len = beat * 4 * m["bars"]
    chords = list(m["chords"])
    shift = int(rng.integers(0, len(chords)))           # jede Version beginnt woanders in der Folge
    chords = chords[shift:] + chords[:shift]
    left, right = np.zeros(n + chord_len), np.zeros(n + chord_len)
    pos, ci = 0, 0
    over = int(0.8 * SR)                                 # Akkorde überlappen weich
    while pos < n:
        root, kind = chords[ci % len(chords)]
        notes = [root + iv for iv in CHORD[kind]]
        seg = min(chord_len + over, len(left) - pos)
        env = _xfade_env(seg, over if pos else 0, over)
        pad = sum(_pad_note(_hz(x - 12), seg, rng) for x in notes) / len(notes)
        bass = _bass(_hz(root - 24), seg, m.get("pulse", False), beat)
        mono = m["pad"] * pad * env + m["bass"] * 0.6 * bass * (env if not m.get("pulse") else 1)
        left[pos:pos + seg] += mono
        right[pos:pos + seg] += mono
        if m["arp"] and m["bell"]:                       # Glocken-Melodie über dem Akkord
            step = int(beat / m["arp"])
            upper = sorted(notes + [notes[0] + 12])
            for j, s in enumerate(range(0, chord_len, step)):
                if rng.random() < 0.18:                  # kleine Pausen = lebendiger
                    continue
                note = upper[(j + int(rng.integers(0, 2))) % len(upper)] + 12
                ln = min(int(1.6 * SR), len(left) - pos - s)
                if ln <= 0:
                    break
                b = _bell(_hz(note), ln) * m["bell"] * 0.5
                pan = 0.5 + 0.35 * (1 if j % 2 else -1)
                left[pos + s:pos + s + ln] += b * (1 - pan)
                right[pos + s:pos + s + ln] += b * pan
        pos += chord_len
        ci += 1
    return np.stack([left[:n], right[:n]], axis=1)


def compose_film(scenes: list[dict], seed: int, fade: float = 1.5) -> np.ndarray:
    """scenes: [{start, dauer, stimmung}] → ganze Filmmusik mit weichen Szenenübergängen."""
    total = max(s["start"] + s["dauer"] for s in scenes)
    out = np.zeros((int(total * SR) + 1, 2))
    xf = int(fade * SR)
    for i, s in enumerate(scenes):
        a = max(0, int(s["start"] * SR) - (xf if i else 0))
        b = min(len(out), int((s["start"] + s["dauer"]) * SR) + (xf if i < len(scenes) - 1 else 0))
        part = compose_scene(s["stimmung"], (b - a) / SR, seed + i * 7919)[: b - a]
        if s.get("atmo", "keine") != "keine":           # Geräusche leise unter die Musik
            part = part + 0.22 * atmo_scene(s["atmo"], (b - a) / SR, seed + i * 104729)[: len(part)]
        env = np.ones(len(part))
        if i and xf:
            env[:xf] = np.sin(np.linspace(0, np.pi / 2, min(xf, len(part)))) ** 2 if len(part) >= xf else env[:xf]
        if i < len(scenes) - 1 and xf and len(part) >= xf:
            env[-xf:] *= np.cos(np.linspace(0, np.pi / 2, xf)) ** 2
        out[a:a + len(part)] += part * env[:, None]
    fi, fo = int(1.5 * SR), int(3.0 * SR)                # Anfang/Ende weich
    out[:fi] *= np.linspace(0, 1, min(fi, len(out)))[:, None]
    out[-fo:] *= np.linspace(1, 0, min(fo, len(out)))[:, None]
    peak = float(np.max(np.abs(out))) or 1.0
    return out * (0.6 / peak)


def _write_wav(path: Path, audio: np.ndarray) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def render_music(scenes: list[dict], seed: int, out: Path) -> None:
    raw = out.with_suffix(".roh.wav")
    _write_wav(raw, compose_film(scenes, seed))
    try:                                                 # etwas Raum (Hall) – klingt wie im Kino
        r = ff._run([ff.FFMPEG, "-y", "-v", "error", "-i", str(raw), "-af",
                     "aecho=0.8:0.6:70|140|230:0.25|0.18|0.1,alimiter=limit=0.9", str(out)])
        if r.returncode != 0 or not out.exists():
            raw.replace(out)
    finally:
        raw.unlink(missing_ok=True)


def _scene_plan(data: dict) -> list[dict]:
    times = data.get("schnitt", {}).get("szenen") or []
    if not times:
        raise HTTPException(400, "Zuerst den Film schneiden (Rohschnitt) – dann weiß der Komponist, wie lang die Szenen sind.")
    by_id = {s["id"]: s for s in data.get("drehbuch", {}).get("szenen", [])}
    chosen = data.get("musik", {}).get("szenen", {})
    atmo = data.get("musik", {}).get("atmo", {})
    return [{"id": t["id"], "start": t["start"], "dauer": t["dauer"],
             "stimmung": chosen.get(t["id"]) if chosen.get(t["id"]) in MOODS else guess_mood(by_id.get(t["id"], {})),
             "atmo": atmo.get(t["id"]) if atmo.get(t["id"]) in ATMOS else guess_atmo(by_id.get(t["id"], {}))}
            for t in times] + _credits_plan(data, times, chosen)


def _credits_plan(data: dict, times: list[dict], chosen: dict) -> list[dict]:
    """Abspann bekommt Musik in der Stimmung der letzten Szene (oder eigene Wahl unter „abspann“), ohne Geräusche."""
    ab = data.get("schnitt", {}).get("abspann")
    if not ab or not times:
        return []
    last = times[-1]["id"]
    by_id = {s["id"]: s for s in data.get("drehbuch", {}).get("szenen", [])}
    last_mood = chosen.get(last) if chosen.get(last) in MOODS else guess_mood(by_id.get(last, {}))
    # Abspann löst die Geschichte auf: nach Spannung fröhlich, nach Traurigkeit ruhig, sonst wie die letzte Szene
    mood = chosen.get("abspann") if chosen.get("abspann") in MOODS else (
        {"spannend": "froehlich", "traurig": "ruhig"}.get(last_mood, last_mood))
    return [{"id": "abspann", "start": ab["start"], "dauer": ab["dauer"], "stimmung": mood, "atmo": "keine"}]


def _place_on_a2(appmod, pid: str, media: dict, volume: float, duration: float) -> None:
    project = appmod.get_project(pid)
    audio = [t for t in project["tracks"] if t["kind"] == "audio"]
    if len(audio) < 2:
        raise HTTPException(400, "Das Projekt hat keine zweite Tonspur (A2) für Musik.")
    audio[1]["clips"] = [{"id": "musik", "mediaId": media["id"], "start": 0, "in": 0,
                          "dur": round(min(duration, float(media.get("duration") or duration)), 3), "volume": volume}]
    appmod.save_project(pid, project)


class ComposeRequest(BaseModel):
    by: str = "Komponist"


def compose(pid: str, by: str = "Komponist") -> dict:
    """Musik für den aktuellen Schnitt erzeugen und auf A2 legen (auch vom Ein-Klick-Film benutzt)."""
    from . import app as appmod
    from .roughcut import _as_media
    with studio._lock:
        data = studio.load(pid)
    md = data.get("musik", {})
    if md.get("aus"):
        return {"ok": True, "aus": True}
    scenes = _scene_plan(data)
    seed = int(hashlib.sha1(pid.encode()).hexdigest()[:6], 16) + int(md.get("version", 0)) * 1013
    key = hashlib.sha1(f"{VERSION}|{seed}|{scenes}".encode()).hexdigest()[:12]
    MUSIC_CACHE.mkdir(parents=True, exist_ok=True)
    out = MUSIC_CACHE / f"{pid}_{key}.wav"
    if not out.exists():
        render_music(scenes, seed, out)
    cache = dict(data.get("schnitt", {}).get("medien", {}))
    media = _as_media(appmod, out, f"Filmmusik_{key}.wav", cache, f"musik:{key}")
    volume = float(md.get("lautstaerke", 0.45))
    total = max(s["start"] + s["dauer"] for s in scenes)
    _place_on_a2(appmod, pid, media, volume, total)
    from .roughcut import prune_generated
    prune_generated(appmod, cache, ("musik:",))
    names = ", ".join(("Abspann" if s["id"] == "abspann" else f"Sz.{i + 1}") + f" {MOODS[s['stimmung']]['name']}"
                      for i, s in enumerate(scenes))
    with studio._lock:
        d = studio.load(pid)
        d["schnitt"] = {**d.get("schnitt", {}), "medien": cache}
        d["musik"] = {**d.get("musik", {}), "datei": f"/media/{media['file']}", "media_id": media["id"],
                      "geplant": {s["id"]: s["stimmung"] for s in scenes},
                      "atmo_geplant": {s["id"]: s["atmo"] for s in scenes}}
        studio._set_status(d, "musik", "pruefen", by)
        studio._log(d, by, "musik", f"Filmmusik komponiert 🎵 ({names})")
        studio._save(pid, d)
    return {"ok": True, "datei": f"/media/{media['file']}", "szenen": scenes}


@router.post("/api/projects/{pid}/studio/musik/komponieren")
def compose_endpoint(pid: str, req: ComposeRequest):
    return compose(pid, req.by)


class OwnMusic(BaseModel):
    media_id: str
    by: str = "Mensch"


@router.post("/api/projects/{pid}/studio/musik/eigene")
def own_music(pid: str, req: OwnMusic):
    from . import app as appmod
    media = next((m for m in appmod._load_media() if m["id"] == req.media_id), None)
    if not media or media.get("kind") != "audio":
        raise HTTPException(400, "Das ist keine Musikdatei.")
    project = appmod.get_project(pid)
    total = max((c["start"] + c["dur"] for t in project["tracks"] for c in t["clips"]), default=0) or media["duration"]
    with studio._lock:
        d = studio.load(pid)
        volume = float(d.get("musik", {}).get("lautstaerke", 0.45))
    _place_on_a2(appmod, pid, media, volume, total)
    with studio._lock:
        d = studio.load(pid)
        d["musik"] = {**d.get("musik", {}), "datei": f"/media/{media['file']}", "media_id": media["id"], "eigene": True}
        studio._set_status(d, "musik", "pruefen", req.by)
        studio._log(d, req.by, "musik", f"Eigene Musik eingesetzt: {media.get('name', '')} 🎵")
        studio._save(pid, d)
    return {"ok": True}
