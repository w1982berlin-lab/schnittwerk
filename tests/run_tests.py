"""SchnittWerk – automatische Tests gegen den laufenden Server.

Start:  .venv/Scripts/python tests/run_tests.py
Legt ein eigenes Testprojekt an und räumt am Ende alles wieder auf.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import os
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
BASE = "http://127.0.0.1:8765"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def call(method, path, body=None, expect=200):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    assert code == expect, f"{method} {path}: erwartet {expect}, bekommen {code}: {raw[:300]!r}"
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


RESULTS = []


def test(fn):
    t0 = time.time()
    try:
        fn()
        RESULTS.append((fn.__name__, True, time.time() - t0, ""))
        print(f"  ✅ {fn.__name__} ({time.time() - t0:.1f} s)")
    except Exception as exc:
        RESULTS.append((fn.__name__, False, time.time() - t0, str(exc)))
        print(f"  ❌ {fn.__name__}: {exc}")
        traceback.print_exc(limit=2)
    return fn


CTX: dict = {}


# ------------------------------------------------------------ Tests

@test
def server_laeuft():
    s = call("GET", "/api/status")
    assert s["app"] == "SchnittWerk" and s["ffmpeg"] is True


@test
def projekt_anlegen():
    p = call("POST", "/api/projects", {"name": "TEST – automatisch", "format": "16:9"})
    assert p["width"] == 1920 and p["height"] == 1080 and len(p["tracks"]) == 5
    CTX["pid"] = p["id"]
    p2 = call("POST", "/api/projects", {"name": "TEST hochkant", "format": "9:16"})
    assert (p2["width"], p2["height"]) == (1080, 1920)
    call("DELETE", f"/api/projects/{p2['id']}")


@test
def studio_grundzustand():
    st = call("GET", f"/api/projects/{CTX['pid']}/studio")
    assert st["version"] >= 1 and all(v["status"] == "offen" for v in st["depts"].values())
    assert len(st["depts"]) == 14
    deps = call("GET", "/api/studio/departments")
    assert [d["id"] for d in deps["departments"]][:2] == ["idee", "drehbuch"]


@test
def studio_bereiche_speichern():
    pid = CTX["pid"]
    v0 = call("GET", f"/api/projects/{pid}/studio/version")["version"]
    call("PUT", f"/api/projects/{pid}/studio/idee", {"data": {"titel": "Testfilm", "idee": "Ein Test.", "sprachen": ["de", "fa"]}, "by": "Mensch"})
    figuren = [{"id": "fig_a", "name": "Anna", "rolle": "Held", "stimme_sprache": "de", "aussehen": "Sie hat rote Haare."},
               {"id": "fig_b", "name": "Behzad", "rolle": "Freund", "stimme_sprache": "fa", "aussehen": "Er trägt eine Brille."}]
    call("PUT", f"/api/projects/{pid}/studio/figuren", {"data": figuren, "by": "Casting", "note": "Test"})
    call("PUT", f"/api/projects/{pid}/studio/orte", {"data": [{"id": "ort_x", "name": "Küche"}], "by": "Szenenbild"})
    drehbuch = {"logline": "Test", "szenen": [
        {"id": "sz1", "titel": "Anfang", "ort_id": "ort_x", "zeilen": [
            {"id": "z1", "figur_id": "fig_a", "text": "Hallo, wie geht es dir?"},
            {"id": "z2", "figur_id": "fig_b", "text": "سلام! خوبم."},
            {"id": "z3", "figur_id": "", "text": "Sie lachen."}]},
        {"id": "sz2", "titel": "Ende", "ort_id": "ort_x", "zeilen": [{"id": "z4", "figur_id": "fig_b", "text": "Grün."}]}]}
    call("PUT", f"/api/projects/{pid}/studio/drehbuch", {"data": drehbuch, "by": "Autor", "status": "pruefen"})
    call("PUT", f"/api/projects/{pid}/studio/storyboard", {"data": [
        {"id": "sh1", "szene_id": "sz1", "einstellung": "Totale", "beschreibung": "Küche, zwei Personen am Tisch.", "dauer": 3},
        {"id": "sh2", "szene_id": "sz1", "einstellung": "Nah", "beschreibung": "Behzad lächelt.", "dauer": 2},
        {"id": "sh3", "szene_id": "sz2", "einstellung": "Detail", "beschreibung": "Ein grünes Blatt.", "dauer": 2}], "by": "Kamera"})
    st = call("GET", f"/api/projects/{pid}/studio")
    assert st["version"] >= v0 + 5
    assert st["idee"]["titel"] == "Testfilm"
    assert st["depts"]["drehbuch"]["status"] == "pruefen"
    assert st["depts"]["figuren"]["status"] == "pruefen"      # KI-Änderung → bitte prüfen
    assert any(v["by"] == "Casting" for v in st["verlauf"])
    assert st["drehbuch"]["szenen"][0]["zeilen"][1]["text"] == "سلام! خوبم."   # Farsi unversehrt


@test
def studio_fehlerhafte_eingaben():
    pid = CTX["pid"]
    call("PUT", f"/api/projects/{pid}/studio/gibtsnicht", {"data": {}}, expect=400)
    call("PUT", f"/api/projects/{pid}/studio/figuren", {"data": {"falsch": 1}}, expect=400)   # Liste erwartet
    call("POST", f"/api/projects/{pid}/studio/idee/status", {"status": "quatsch"}, expect=400)
    call("GET", "/api/projects/zzzzzzzzzz/studio", expect=400)
    call("GET", "/api/projects/0000000000/studio", expect=404)


@test
def auftraege_und_pruefungen():
    pid = CTX["pid"]
    t = call("POST", f"/api/projects/{pid}/tasks", {"dept": "drehbuch", "text": "Mehr Spannung", "by": "Mensch"})
    assert t["agent"] == "Autor" and t["status"] == "offen"
    assert any(x["id"] == t["id"] for x in call("GET", "/api/tasks/open"))
    call("PATCH", f"/api/projects/{pid}/tasks/{t['id']}", {"status": "arbeit", "by": "Autor"})
    call("PATCH", f"/api/projects/{pid}/tasks/{t['id']}", {"status": "fertig", "by": "Autor", "result": "ok"})
    assert not any(x["id"] == t["id"] for x in call("GET", "/api/tasks/open"))
    call("POST", f"/api/projects/{pid}/studio/review", {"dept": "drehbuch", "by": "Prüfer", "score": 8, "notes": "gut", "passed": True})
    call("POST", f"/api/projects/{pid}/studio/drehbuch/status", {"status": "fertig", "by": "Mensch"})
    st = call("GET", f"/api/projects/{pid}/studio")
    assert st["depts"]["drehbuch"]["status"] == "fertig" and st["pruefungen"][-1]["score"] == 8


@test
def stimmen_liste_und_probe():
    voices = call("GET", "/api/tts/voices")
    langs = {v["language"] for v in voices}
    assert {"de", "en", "fa"} <= langs, langs
    r = call("POST", "/api/tts/preview", {"voice": "de_DE-thorsten-high", "text": "Das ist ein Test.", "speed": 1})
    audio = urllib.request.urlopen(BASE + r["url"]).read()
    tmp = Path(tempfile.gettempdir()) / "sw_test_probe.mp3"
    tmp.write_bytes(audio)
    from server import ffmpeg_tools as ff
    dur = ff.probe(tmp)["duration"]
    tmp.unlink(missing_ok=True)
    assert 0.6 < dur < 5, dur                                  # echte Sprache, nicht leer
    call("POST", "/api/tts/preview", {"voice": "de_DE-thorsten-high", "text": "سلام", "speed": 1}, expect=400)  # falsche Sprache


@test
def stimmen_aufnehmen():
    pid = CTX["pid"]
    call("PUT", f"/api/projects/{pid}/studio/stimmen", {"data": {"besetzung": {
        "fig_a": {"voice": "de_DE-kerstin-medium", "speed": 1.05, "pitch": 3},
        "fig_b": {"voice": "fa_IR-amir-medium", "speed": 0.95, "voice_de": "de_DE-thorsten-high"}}}, "by": "Sprecher-Regie"})
    call("POST", f"/api/projects/{pid}/studio/stimmen/render", {"by": "Sprecher-Regie"})
    for _ in range(120):
        j = call("GET", f"/api/projects/{pid}/studio/stimmen/render")
        if not j["running"]:
            break
        time.sleep(0.5)
    assert not j["errors"], j["errors"]
    z = call("GET", f"/api/projects/{pid}/studio")["stimmen"]["zeilen"]
    assert set(z) == {"z1", "z2", "z4"}, z.keys()            # Aktion z3 wird nicht gesprochen
    assert z["z2"]["voice"].startswith("fa_IR") and z["z4"]["voice"].startswith("de_DE")   # Sprache automatisch
    assert all(v["duration"] > 0.3 for v in z.values())
    assert z["z1"]["pitch"] == 3 and z["z2"]["pitch"] == 0               # Tonhöhe je Figur


@test
def rohschnitt():
    pid = CTX["pid"]
    r = call("POST", f"/api/projects/{pid}/studio/rohschnitt", {"by": "Cutterin"})
    assert r["einstellungen"] == 3 and r["zeilen"] == 3, r
    p = call("GET", f"/api/projects/{pid}")
    tr = {t["id"]: t for t in p["tracks"]}
    v, a, t = tr["V1"]["clips"], tr["A1"]["clips"], tr["T1"]["clips"]
    assert len(v) == 4 and len(a) == 3 and len(t) == 4          # + Abspann-Tafel, + Filmtitel
    # lückenlos: jede Einstellung beginnt, wo die vorige endet
    for x, y in zip(v, v[1:]):
        assert abs(x["start"] + x["dur"] - y["start"]) < 0.01
    # Stimmen liegen innerhalb ihrer Szene und überlappen nicht
    for x, y in zip(a, a[1:]):
        assert x["start"] + x["dur"] <= y["start"] + 0.001
    assert abs(r["laenge"] - (v[-1]["start"] + v[-1]["dur"])) < 0.05
    # zweiter Lauf nutzt vorhandene Tafeln/Stimmen wieder (keine doppelten Medien)
    n_before = len(call("GET", "/api/media"))
    call("POST", f"/api/projects/{pid}/studio/rohschnitt", {"by": "Cutterin"})
    assert len(call("GET", "/api/media")) == n_before


@test
def musik_komponieren():
    pid = CTX["pid"]
    st = call("GET", f"/api/projects/{pid}/studio")
    assert [s["id"] for s in st["schnitt"]["szenen"]] == ["sz1", "sz2"]
    call("PUT", f"/api/projects/{pid}/studio/musik", {"data": {"szenen": {"sz2": "magisch"}, "atmo": {"sz1": "regen"}, "lautstaerke": 0.3}, "by": "Komponist"})
    r = call("POST", f"/api/projects/{pid}/studio/musik/komponieren", {"by": "Komponist"})
    moods = {s["id"]: s["stimmung"] for s in r["szenen"]}
    atmos = {s["id"]: s["atmo"] for s in r["szenen"]}
    assert atmos["sz1"] == "regen" and all(v in ("regen", "wind", "stadt", "keine") for v in atmos.values()), atmos
    assert moods["sz2"] == "magisch" and moods["sz1"] in ("froehlich", "ruhig", "traurig", "spannend", "magisch")
    p = call("GET", f"/api/projects/{pid}")
    a2 = [t for t in p["tracks"] if t["kind"] == "audio"][1]["clips"]
    total = max(c["start"] + c["dur"] for t in p["tracks"] if t["kind"] != "audio" for c in t["clips"])
    assert len(a2) == 1 and a2[0]["volume"] == 0.3 and abs(a2[0]["dur"] - total) < 0.3, (a2, total)
    from server import ffmpeg_tools as ff
    m = next(x for x in call("GET", "/api/media") if x["id"] == a2[0]["mediaId"])
    assert m["kind"] == "audio" and abs(m["duration"] - total) < 0.3
    # gleiche Einstellungen → gleiche Datei wiederverwendet (keine neuen Medien)
    n = len(call("GET", "/api/media"))
    call("POST", f"/api/projects/{pid}/studio/musik/komponieren", {"by": "Komponist"})
    assert len(call("GET", "/api/media")) == n


@test
def eigenes_bild_im_rohschnitt():
    """Ein eingesetztes Bild ersetzt die Platzhalter-Tafel dieser Einstellung."""
    from server import ffmpeg_tools as ff
    pid = CTX["pid"]
    img = Path(tempfile.gettempdir()) / "sw_test_bild.png"
    subprocess.run([ff.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x33aa55:s=640x360", "-frames:v", "1", str(img)], check=True)
    m = call("POST", "/api/media/import", {"path": str(img)})
    CTX["bild_media"] = m["id"]
    st = call("GET", f"/api/projects/{pid}/studio")
    sb = st["storyboard"]
    sb[1]["bild"] = "/media/" + urllib.parse.quote(m["file"])
    call("PUT", f"/api/projects/{pid}/studio/storyboard", {"data": sb, "by": "Mensch"})
    call("POST", f"/api/projects/{pid}/studio/rohschnitt", {"by": "Cutterin"})
    v1 = next(t for t in call("GET", f"/api/projects/{pid}")["tracks"] if t["id"] == "V1")["clips"]
    assert v1[1]["mediaId"] == m["id"], v1[1]
    assert v1[0]["mediaId"] != m["id"]
    img.unlink(missing_ok=True)


@test
def schutz_vor_ueberschreiben():
    pid = CTX["pid"]
    p = call("GET", f"/api/projects/{pid}")
    old = dict(p)
    call("PUT", f"/api/projects/{pid}", p)                     # aktueller Stand → ok
    call("PUT", f"/api/projects/{pid}", old, expect=409)       # veralteter Stand → abgelehnt
    assert call("GET", f"/api/projects/{pid}/version")["version"] == old["version"] + 1
    # Aufnahmen (stimmen.zeilen) kann ein Client nicht mit alter/leerer Kopie löschen
    st = call("GET", f"/api/projects/{pid}/studio")["stimmen"]
    call("PUT", f"/api/projects/{pid}/studio/stimmen", {"data": {"besetzung": st["besetzung"], "zeilen": {}}, "by": "Mensch"})
    assert call("GET", f"/api/projects/{pid}/studio")["stimmen"]["zeilen"] == st["zeilen"]
    call("POST", f"/api/projects/{pid}/export", {"quality": "..\\..\\x"}, expect=400)
    from server.roughcut import _num
    assert (_num("4s"), _num("2,5 s"), _num(None), _num("abc")) == (4.0, 2.5, 3.0, 3.0)


def _raw(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return r.read(), r.headers


@test
def untertitel_sprachen_und_srt():
    pid = CTX["pid"]
    call("PUT", f"/api/projects/{pid}/studio/untertitel", {"data": {"im_film": "original", "texte": {
        "z1": {"de": "Hallo, wie geht es dir?", "en": "Hello, how are you?", "fa": "سلام، حالت چطوره؟"},
        "z2": {"de": "Hallo! Mir geht's gut.", "en": "Hi! I'm fine.", "fa": "سلام! خوبم."},
        "z4": {"de": "Grün.", "en": "Green.", "fa": "سبز."}}}, "by": "Übersetzer"})
    # Englisch in den Film übernehmen – ohne neuen Rohschnitt
    r = call("POST", f"/api/projects/{pid}/untertitel/anwenden", {"lang": "en", "by": "Test"})
    assert r["lang"] == "en" and r["changed"] == 3, r
    t1 = next(t for t in call("GET", f"/api/projects/{pid}")["tracks"] if t["id"] == "T1")["clips"]
    assert [c["text"] for c in sorted(t1, key=lambda c: c["start"]) if c.get("zeile_id")] == ["Hello, how are you?", "Hi! I'm fine.", "Green."]
    assert call("GET", f"/api/projects/{pid}/studio")["untertitel"]["im_film"] == "en"
    # SRT Farsi: BOM, CRLF, richtige Zeiten
    body, headers = _raw(f"/api/projects/{pid}/untertitel/fa.srt")
    assert body.startswith(b"\xef\xbb\xbf") and b"\r\n" in body
    srt = body.decode("utf-8-sig")
    assert srt.count(" --> ") == 3 and "سلام، حالت چطوره؟" in srt and "سبز." in srt
    first = sorted((c for c in t1 if c.get("zeile_id")), key=lambda c: c["start"])[0]
    from server.subtitles import _srt_time
    assert f"{_srt_time(first['start'])} --> {_srt_time(first['start'] + first['dur'])}" in srt
    assert "attachment" in headers.get("Content-Disposition", "")
    # Original = gesprochene Sprache; ungültige Sprache abgelehnt
    assert "سلام! خوبم." in _raw(f"/api/projects/{pid}/untertitel/original.srt")[0].decode("utf-8-sig")
    call("GET", f"/api/projects/{pid}/untertitel/xx.srt", expect=400)
    assert _srt_time(3661.5) == "01:01:01,500"
    # zurück auf Original
    assert call("POST", f"/api/projects/{pid}/untertitel/anwenden", {"lang": "original"})["changed"] == 3


@test
def export_mp4():
    pid = CTX["pid"]
    call("POST", f"/api/projects/{pid}/export", {"quality": "vorschau", "by": "Test"})
    for _ in range(240):
        j = call("GET", f"/api/projects/{pid}/export")
        if not j["running"]:
            break
        time.sleep(0.5)
    assert not j["error"], j["error"]
    from server import ffmpeg_tools as ff
    path = ROOT / "exports" / Path(j["file"]).name
    CTX["export"] = path
    info = ff.probe(path)
    assert info["kind"] == "video" and info["has_audio"], info
    assert abs(info["duration"] - j["duration"]) < 0.2, (info["duration"], j["duration"])
    assert (info["width"], info["height"]) == (960, 540)


def _export_wait(pid, quality="vorschau"):
    job = call("POST", f"/api/projects/{pid}/export", {"quality": quality, "by": "Test"})
    for _ in range(480):
        j = call("GET", f"/api/projects/{pid}/export")
        if not j["running"]:
            break
        time.sleep(0.5)
    assert not j["error"], j["error"]
    return job, j, ROOT / "exports" / Path(j["file"]).name


@test
def kamerabewegungen():
    from server import export as ex
    from server.roughcut import _motion_for
    assert [_motion_for({"bewegung": b}, 1) for b in ("Schwenk", "Fahrt", "Zoom", "Handkamera", "Steht still", "")] == \
        ["pan_lr", "push", "zoom_in", "shake", "still", "zoom_in"]
    assert _motion_for({"bewegung": "Schwenk"}, 2) == "pan_rl"
    assert all("," not in "".join(ex.motion_expr(m, 90, 30)) for m in ex.MOTIONS)   # Komma würde Filter trennen
    pid = CTX["pid"]
    p = call("GET", f"/api/projects/{pid}")
    v1 = next(t for t in p["tracks"] if t["id"] == "V1")
    for c, mo in zip(v1["clips"], ("shake", "pan_rl", "push")):
        c["motion"] = mo
    call("PUT", f"/api/projects/{pid}", p)
    _, j, path = _export_wait(pid)
    path.unlink(missing_ok=True)


@test
def uebergaenge_zwischen_szenen():
    """Rohschnitt blendet Szenen ab/auf; Export zeigt am Anfang Schwarz, danach Bild."""
    from server import export as ex, ffmpeg_tools as ff
    assert ex.fade_times({"dur": 2, "fade_in": 5, "fade_out": "x"}) == (1.0, 0.0)   # höchstens halbe Länge, Unsinn → 0
    assert ex._fade_filter({"dur": 2}, 60, 30, False) == ""
    assert ":alpha=1" in ex._fade_filter({"dur": 2, "fade_out": 0.5}, 60, 30, True)
    pid = CTX["pid"]
    v1 = next(t for t in call("GET", f"/api/projects/{pid}")["tracks"] if t["id"] == "V1")["clips"]
    clips = sorted(v1, key=lambda c: c["start"])
    assert clips[0].get("fade_in") == 1.0 and clips[-1].get("fade_out") == 1.5, (clips[0], clips[-1])
    assert sum(1 for c in clips if c.get("fade_in")) >= 2          # auch beim Szenenwechsel
    _, j, path = _export_wait(pid)

    def luma(t):
        raw = subprocess.run([ff.FFMPEG, "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                              "-vf", "scale=32:18,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return sum(raw) / max(1, len(raw))
    dark, bright = luma(0.0), luma(min(1.6, clips[0]["dur"] * 0.8))
    path.unlink(missing_ok=True)
    assert dark < 6 and bright > dark + 10, (dark, bright)


@test
def tafeln_mit_sonderzeichen_und_farsi():
    """„100%“ im Titel darf nichts kaputt machen; Farsi bekommt eine Schrift mit persischen Buchstaben."""
    import tempfile as _tf
    from server.roughcut import _credits_card, font_for, fit_size
    from server.poster import render_poster
    from server.music import guess_atmo
    assert font_for("چراغ سبز") != font_for("Grün")
    assert fit_size("x" * 200, 92, 1152) < 20 or fit_size("x" * 200, 92, 1152) == 18
    with _tf.TemporaryDirectory() as td:
        assert _credits_card(Path(td) / "a.png", 640, 360, "100% Liebe %{pts}", ["سارا  ·  Stimme: X", "Tom"])
        assert render_poster(Path(td) / "b.png", None, "چراغ سبز " * 6, ["50% Regen"], "mit  علی")
    assert [guess_atmo({"handlung": t}) for t in ("Ein aufregender Tag", "Der Autor", "verregneter Morgen")] == \
        ["keine", "keine", "regen"]


@test
def geoeffnete_datei_loeschen():
    """Windows: Medium, das gerade offen ist (Player), wird nicht halb gelöscht – klare Meldung, Eintrag bleibt."""
    from server import ffmpeg_tools as ff
    wav = Path(tempfile.gettempdir()) / "sw_test_offen.wav"
    subprocess.run([ff.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(wav)], check=True)
    m = call("POST", "/api/media/import", {"path": str(wav)})
    wav.unlink(missing_ok=True)
    target = ROOT / "media" / m["file"]
    fh = open(target, "rb")                                   # wie ein Player, der die Datei offen hält
    try:
        if os.name == "nt":
            call("DELETE", f"/api/media/{m['id']}", expect=409)
            assert any(x["id"] == m["id"] for x in call("GET", "/api/media")) and target.exists()
    finally:
        fh.close()
    call("DELETE", f"/api/media/{m['id']}", expect=200)
    assert not target.exists() and not any(x["id"] == m["id"] for x in call("GET", "/api/media"))


@test
def ganzes_team_los():
    """Ein Knopf: jede nicht fertige Planungs-Station bekommt einen Auftrag; Wünsche landen in der Idee."""
    p = call("POST", "/api/projects", {"name": "TEST Team", "format": "16:9"})
    pid = p["id"]
    try:
        call("POST", f"/api/projects/{pid}/tasks/team", {"text": "x", "laenge_sek": 45}, expect=400)
        r = call("POST", f"/api/projects/{pid}/tasks/team",
                 {"text": "Ein Drache hat Angst vor Feuer", "sprachen": ["fa", "de", "xx"], "laenge_sek": 90, "by": "Test"})
        depts = [t["dept"] for t in r["auftraege"]]
        assert depts == ["idee", "drehbuch", "figuren", "orte", "look", "storyboard", "stimmen", "musik", "untertitel"], depts
        assert len({t["gruppe"] for t in r["auftraege"]}) == 1 and "Drache" in r["auftraege"][0]["text"]
        st = call("GET", f"/api/projects/{pid}/studio")
        assert st["idee"]["idee"] == "Ein Drache hat Angst vor Feuer" and st["idee"]["sprachen"] == ["fa", "de"]
        assert st["idee"]["laenge_sek"] == 90 and st["depts"]["drehbuch"]["status"] == "offen"   # wartet in der Reihe
        opened = [t for t in call("GET", "/api/tasks/open") if t["project"] == pid]
        assert [t["dept"] for t in opened] == depts                    # Reihenfolge bleibt für den Wächter
        call("POST", f"/api/projects/{pid}/tasks/team", {"by": "Test"}, expect=400)   # alles schon in Arbeit
        call("PATCH", f"/api/projects/{pid}/tasks/{r['auftraege'][1]['id']}", {"status": "arbeit", "by": "Autor"})
        assert call("GET", f"/api/projects/{pid}/studio")["depts"]["drehbuch"]["status"] == "arbeit"     # übernommen → leuchtet
        call("PATCH", f"/api/projects/{pid}/tasks/{r['auftraege'][1]['id']}", {"status": "abgebrochen", "by": "Autor"})
        assert call("GET", f"/api/projects/{pid}/studio")["depts"]["drehbuch"]["status"] == "offen"      # abgebrochen → wie vorher
        for t in r["auftraege"][2:]:                                    # Station fertig → kein neuer Auftrag dafür
            call("PATCH", f"/api/projects/{pid}/tasks/{t['id']}", {"status": "abgebrochen", "by": "Test"})
        call("POST", f"/api/projects/{pid}/studio/idee/status", {"status": "pruefen", "by": "Test"})
        call("PATCH", f"/api/projects/{pid}/tasks/{r['auftraege'][0]['id']}", {"status": "fertig", "by": "Test"})
        call("PATCH", f"/api/projects/{pid}/tasks/{r['auftraege'][0]['id']}", {"status": "arbeit", "by": "Test"})
        assert call("GET", f"/api/projects/{pid}/studio")["depts"]["idee"]["status"] == "pruefen"    # erledigt bleibt erledigt
        call("POST", f"/api/projects/{pid}/studio/drehbuch/status", {"status": "fertig", "by": "Test"})
        call("POST", f"/api/projects/{pid}/studio/figuren/status", {"status": "pruefen", "by": "Test"})
        r2 = call("POST", f"/api/projects/{pid}/tasks/team", {"by": "Test"})
        d2 = [t["dept"] for t in r2["auftraege"]]
        assert "drehbuch" not in d2 and "idee" not in d2 and "figuren" not in d2 and "orte" in d2, d2   # fertig/anschauen → übersprungen
    finally:
        call("DELETE", f"/api/projects/{pid}")


@test
def video_liste_und_loeschen_robust():
    """Projekt-Liste der Videos: paralleler Export verliert keinen Eintrag, kaputte Datei stürzt nicht ab;
    Löschen „alles oder nichts“ übersteht eine Datei, die zwischendurch verschwindet."""
    from server import export as ex
    from server.fsutil import remove_all
    td = Path(tempfile.mkdtemp(prefix="sw_idx_"))
    old_dir, old_index, old_jobs = ex.EXPORT_DIR, ex.INDEX, dict(ex._jobs)
    try:
        ex.EXPORT_DIR, ex.INDEX = td, td / "_projekte.json"
        ex._jobs.clear()
        ex._jobs["aaa"] = {"running": True, "out": "Film_A.mp4"}       # A rendert noch, Datei gibt es noch nicht
        ex._remember_export("Film_A.mp4", "aaa")
        ex._remember_export("Film_B.mp4", "bbb")
        assert ex._read_index() == {"Film_A.mp4": "aaa", "Film_B.mp4": "bbb"}, ex._read_index()
        ex.INDEX.write_text("[1, 2]", encoding="utf-8")
        assert ex._read_index() == {}
        ex._remember_export("Film_C.mp4", "ccc")                       # kein Absturz
    finally:
        ex.EXPORT_DIR, ex.INDEX = old_dir, old_index
        ex._jobs.clear(); ex._jobs.update(old_jobs)
    a_, b_ = td / "a.mp4", td / "b.mp4"
    a_.write_bytes(b"a")
    assert remove_all([a_, b_]) and not a_.exists()                    # b gibt es nicht → zählt als weg
    assert not list(td.glob("*.weg"))
    import shutil as _sh
    _sh.rmtree(td, ignore_errors=True)


@test
def zeitmaschine():
    """Jede Änderung merkt sich den alten Stand; Zurückholen klappt und ist selbst wieder rückgängig machbar."""
    pid = CTX["pid"]
    before = call("GET", f"/api/projects/{pid}/studio")["idee"]
    call("PUT", f"/api/projects/{pid}/studio/idee", {"data": {**before, "titel": "Kaputt gemacht"}, "by": "Autor"})
    hist = call("GET", f"/api/projects/{pid}/studio/idee/verlauf")
    assert hist and hist[0]["info"] == before["titel"], hist[:2]
    call("POST", f"/api/projects/{pid}/studio/idee/zurueck", {"index": 0, "by": "Mensch"})
    st = call("GET", f"/api/projects/{pid}/studio")
    assert st["idee"]["titel"] == before["titel"] and st["depts"]["idee"]["status"] == "pruefen"
    hist2 = call("GET", f"/api/projects/{pid}/studio/idee/verlauf")
    assert hist2[0]["info"] == "Kaputt gemacht"                               # auch das Zurückholen ist umkehrbar
    call("POST", f"/api/projects/{pid}/studio/idee/zurueck", {"index": 99}, expect=404)
    call("POST", f"/api/projects/{pid}/studio/idee/zurueck", {"t": 123.0}, expect=404)
    # Tipp-Serie derselben Person = nur EINE neue Version (die Fassung davor bleibt erhalten)
    n0 = len(call("GET", f"/api/projects/{pid}/studio/idee/verlauf"))
    cur = call("GET", f"/api/projects/{pid}/studio")["idee"]
    for i in range(4):
        call("PUT", f"/api/projects/{pid}/studio/idee", {"data": {**cur, "regeln": f"Entwurf {i}"}, "by": "Dramaturg"})
    h3 = call("GET", f"/api/projects/{pid}/studio/idee/verlauf")
    assert len(h3) == n0 + 1 and h3[0]["info"] == cur["titel"], (n0, h3[:3])
    # Zurückholen per Zeitstempel
    call("POST", f"/api/projects/{pid}/studio/idee/zurueck", {"t": h3[0]["t"]})
    assert call("GET", f"/api/projects/{pid}/studio")["idee"].get("regeln", "") == cur.get("regeln", "")
    call("GET", f"/api/projects/{pid}/studio/quatsch/verlauf", expect=400)
    # Stimmen: Zurückholen lässt die Aufnahmen (zeilen) in Ruhe
    zeilen = call("GET", f"/api/projects/{pid}/studio")["stimmen"].get("zeilen", {})
    sv = call("GET", f"/api/projects/{pid}/studio")["stimmen"]
    call("PUT", f"/api/projects/{pid}/studio/stimmen", {"data": {**sv, "besetzung": {}}, "by": "Test"})
    call("POST", f"/api/projects/{pid}/studio/stimmen/zurueck", {"index": 0})
    sv2 = call("GET", f"/api/projects/{pid}/studio")["stimmen"]
    assert sv2["besetzung"] == sv["besetzung"] and sv2.get("zeilen", {}) == zeilen
    names = [p["id"] for p in call("GET", "/api/projects")]
    assert len(names) == len(set(names))                                     # Verlaufsdatei ist kein „Projekt“


@test
def schnitt_in_sprechpausen():
    """Bildwechsel wandern in Sprechpausen – nie mitten ins Wort, Einstellungen bleiben >= 1 s, Szenengrenzen fest."""
    from server.roughcut import snap_cuts
    assert snap_cuts([0, 3, 6, 9], [(2.0, 4.0), (5.5, 6.5)]) == [0, 1.85, 5.35, 9]
    assert snap_cuts([0, 3, 6], [(1.0, 5.5)]) == [0, 3, 6]                  # keine Pause nah genug → bleibt
    assert snap_cuts([0, 1.5, 2.4], [(0.5, 1.9)]) == [0, 1.5, 2.4]          # sonst würde eine Einstellung < 1 s
    assert snap_cuts([0, 4, 8], [(3.9, 4.6), (4.6, 5.0)]) == [0, 3.75, 8]   # nicht in den nächsten Satz schieben
    pid = CTX["pid"]
    p = call("GET", f"/api/projects/{pid}")
    v1 = sorted(next(t for t in p["tracks"] if t["id"] == "V1")["clips"], key=lambda c: c["start"])
    for x, y in zip(v1, v1[1:]):
        assert abs(x["start"] + x["dur"] - y["start"]) < 0.01 and x["dur"] >= 0.99, (x, y)


@test
def titel_und_abspann():
    """Rohschnitt: Filmtitel am Anfang, Abspann-Tafel mit Figuren + Stimmen am Ende, Musik läuft bis zum Schluss."""
    from server.roughcut import credits_lines, _voice_name
    assert _voice_name("de_DE-thorsten_emotional-medium:neutral") == "Thorsten Emotional"
    assert credits_lines({"figuren": [{"id": "a", "name": "Mira"}, {"id": "b", "name": ""}],
                          "stimmen": {"besetzung": {"a": {"voice": "de_DE-kerstin-medium"}}}}) == ["Mira  ·  Stimme: Kerstin"]
    pid = CTX["pid"]
    st = call("GET", f"/api/projects/{pid}/studio")
    p = call("GET", f"/api/projects/{pid}")
    clips = sorted(next(t for t in p["tracks"] if t["id"] == "V1")["clips"], key=lambda c: c["start"])
    last = clips[-1]
    assert last.get("abspann") and last["dur"] == 7.0 and last["fade_out"] == 1.5 and clips[-2]["fade_out"] == 0.4
    ab = st["schnitt"]["abspann"]
    assert abs(ab["start"] - last["start"]) < 0.01 and abs(st["schnitt"]["laenge"] - (last["start"] + 7)) < 0.05
    texts = next(t for t in p["tracks"] if t["id"] == "T1")["clips"]
    titles = [c for c in texts if c.get("titel")]
    if st["idee"].get("titel"):
        first_line = min((c["start"] for c in texts if c.get("zeile_id")), default=99)
        assert len(titles) == 1 and titles[0]["text"] == st["idee"]["titel"] and first_line >= 3.0, (titles, first_line)
        assert titles[0]["style"]["y"] == 74, titles[0]["style"]       # Testfilm hat nur Platzhalter-Tafeln → Titel unten
    import urllib.request
    with urllib.request.urlopen(f"{BASE}/api/projects/{pid}/untertitel/original.srt") as resp:
        assert st["idee"]["titel"] not in resp.read().decode("utf-8-sig")        # Titel gehört nicht in die Untertitel
    r = call("POST", f"/api/projects/{pid}/studio/musik/komponieren", {"by": "Test"})
    assert r["szenen"][-1]["id"] == "abspann" and r["szenen"][-1]["atmo"] == "keine"
    p = call("GET", f"/api/projects/{pid}")
    a2 = [t for t in p["tracks"] if t["kind"] == "audio"][1]["clips"]
    assert abs(a2[0]["dur"] - (last["start"] + 7)) < 0.3, a2


@test
def titelbild():
    """Titelbild: ohne echtes Filmbild Neon-Verlauf, PNG 1280×720, abrufbar; Logline auf 2 Zeilen gekürzt."""
    from server.poster import poster_texts
    t, lines, cast = poster_texts({"idee": {"titel": "X"}, "drehbuch": {"logline": "wort " * 60},
                                   "figuren": [{"name": "Bahram (Baba)"}, {"name": "Leni"}]})
    assert t == "X" and len(lines) == 2 and lines[1].endswith("…") and cast == "mit  Bahram  ·  Leni"
    pid = CTX["pid"]
    r = call("POST", f"/api/projects/{pid}/titelbild", {"by": "Test"})
    assert r["ok"] and r["url"].startswith("/exports/") and call("GET", f"/api/projects/{pid}/titelbild")["url"] == r["url"]
    body, headers = _raw(r["url"])
    assert body[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = int.from_bytes(body[16:20], "big"), int.from_bytes(body[20:24], "big")
    assert (w, h) == (1280, 720), (w, h)
    from urllib.parse import unquote
    CTX["titelbild"] = ROOT / "exports" / unquote(r["url"].split("/")[-1].split("?")[0])
    assert CTX["titelbild"].is_file()


@test
def film_check():
    """Film-Check misst das fertige Video; Bewertungsregeln stimmen (geplante Blenden ≠ schwarzes Loch)."""
    from server.filmcheck import evaluate
    good = {"duration": 30.0, "blacks": [(0.0, 0.6), (28.5, 30.0)], "silences": [], "lufs": -16.0, "peak": -1.6}
    assert all(c["ok"] for c in evaluate(good, 30.0))
    bad = {"duration": 25.0, "blacks": [(10.0, 11.0)], "silences": [(20.0, 25.0)], "lufs": -28.0, "peak": 0.2}
    assert [c["ok"] for c in evaluate(bad, 30.0)] == [False] * 5
    black = {"duration": 15.0, "blacks": [(0.0, 14.97)], "silences": [], "lufs": -16.0, "peak": -2.0}
    assert not {c["id"]: c for c in evaluate(black, 15.0)}["schwarz"]["ok"]      # ganz schwarzer Film
    tail = {"duration": 40.0, "blacks": [(20.0, 40.0)], "silences": [], "lufs": -16.0, "peak": -2.0}
    assert not {c["id"]: c for c in evaluate(tail, 40.0)}["schwarz"]["ok"]       # langes Schwarz am Ende
    mute = {c["id"]: c for c in evaluate({**good, "lufs": -70.0, "peak": None}, 30.0)}
    assert not mute["lautheit"]["ok"] and mute["lautheit"]["text"] == "kein Ton gefunden"
    from server.export import normalize_wav
    from server import ffmpeg_tools as ff
    silent = Path(tempfile.gettempdir()) / "sw_test_still.wav"
    subprocess.run([ff.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "2",
                    str(silent)], check=True)
    assert normalize_wav(silent) == 0.0                           # Stille wird nicht hochgedreht
    silent.unlink(missing_ok=True)
    pid = CTX["pid"]
    other = call("POST", "/api/projects", {"name": "TEST ohne Video", "format": "16:9"})
    call("POST", f"/api/projects/{other['id']}/filmcheck", {"by": "Test"}, expect=400)
    call("DELETE", f"/api/projects/{other['id']}")
    _, j, path = _export_wait(pid)
    try:
        r = call("POST", f"/api/projects/{pid}/filmcheck", {"by": "Test"})
        names = {c["id"]: c for c in r["punkte"]}
        assert r["datei"] == path.name and set(names) == {"laenge", "lautheit", "spitzen", "schwarz", "stille"}
        assert names["laenge"]["ok"] and names["stille"]["ok"] and names["spitzen"]["ok"], r
        assert names["lautheit"]["ok"], names["lautheit"]                     # Export normalisiert auf ≈ −16 LUFS
        assert call("GET", f"/api/projects/{pid}/filmcheck")["datei"] == path.name
    finally:
        path.unlink(missing_ok=True)


@test
def videos_loeschen_und_aufraeumen():
    """🗑 einzelnes Video und 🧹 alte Videos löschen – nur eigene .mp4 im exports-Ordner."""
    import shutil as _sh
    pid = CTX["pid"]
    src = CTX["export"]
    copies = []
    for i in range(3):
        dst = src.with_name(src.stem + f"_kopie{i}.mp4")
        _sh.copyfile(src, dst)
        os.utime(dst, (time.time() - 100 * (i + 1),) * 2)           # älter als das Original
        copies.append(dst)
    from urllib.parse import quote as _q
    if os.name == "nt":                                             # Video läuft gerade im Player → 409, bleibt ganz
        with open(copies[2], "rb"):
            call("DELETE", f"/api/exports/{_q(copies[2].name)}", expect=409)
        assert copies[2].exists() and not copies[2].with_name(copies[2].name + ".weg").exists()
    call("DELETE", f"/api/exports/{_q(copies[2].name)}")
    assert not copies[2].exists()
    call("DELETE", "/api/exports/..%2Fserver%2Fapp.py", expect=404)
    call("DELETE", "/api/exports/nicht_da.mp4", expect=404)
    if os.name == "nt":                                             # offenes Video zählt nicht als gelöscht
        with open(copies[1], "rb"):
            r = call("POST", f"/api/projects/{pid}/exports/aufraeumen", {"behalten": 1})
        assert r["geloescht"] == 1 and r["offen"] == 1 and copies[1].exists(), r
    r = call("POST", f"/api/projects/{pid}/exports/aufraeumen", {"behalten": 1})
    assert src.exists() and not any(c.exists() for c in copies), r


@test
def videos_je_projekt_und_aufraeumen():
    pid = CTX["pid"]
    mine = {f["name"] for f in call("GET", f"/api/exports?projekt={pid}")}
    assert CTX["export"].name in mine
    other = call("POST", "/api/projects", {"name": "TEST anderes", "format": "1:1"})
    assert CTX["export"].name not in {f["name"] for f in call("GET", f"/api/exports?projekt={other['id']}")}
    call("DELETE", f"/api/projects/{other['id']}")
    same = call("POST", "/api/projects", {"name": call("GET", f"/api/projects/{pid}")["name"], "format": "1:1"})
    try:                                                            # gleicher Name ≠ gleiches Projekt
        assert CTX["export"].name not in {f["name"] for f in call("GET", f"/api/exports?projekt={same['id']}")}
    finally:
        call("DELETE", f"/api/projects/{same['id']}")
    # veraltete erzeugte Medien (z. B. Tafel nach Bildwechsel) werden entfernt, benutzte bleiben
    st = call("GET", f"/api/projects/{pid}/studio")
    used = {c["mediaId"] for t in call("GET", f"/api/projects/{pid}")["tracks"] for c in t["clips"]}
    media_ids = {m["id"] for m in call("GET", "/api/media")}
    for key, mid in st["schnitt"]["medien"].items():
        assert mid in media_ids, key
        if key.startswith(("tafel:", "voice:")):
            assert mid in used, f"veraltetes Medium nicht aufgeräumt: {key}"


@test
def export_zwischenspeicher():
    """Zweiter Export ohne Änderung: keine Einstellung wird neu gerendert."""
    job, j, path = _export_wait(CTX["pid"])
    assert job.get("segments_new") == 0, job
    path.unlink(missing_ok=True)


def _band_rms(path: Path, start: float, dur: float) -> float:
    """Lautstärke (dB) des 1-kHz-Testtons in einem Zeitfenster."""
    from server import ffmpeg_tools as ff
    r = subprocess.run([ff.FFMPEG, "-v", "info", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", str(path),
                        "-af", "bandpass=f=1000:width_type=h:w=40,bandpass=f=1000:width_type=h:w=40,volumedetect",
                        "-vn", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    line = next(l for l in r.stderr.splitlines() if "mean_volume" in l)
    return float(line.split("mean_volume:")[1].split("dB")[0])


@test
def export_musik_ducking():
    """Musik auf A2 wird leiser, solange auf A1 gesprochen wird."""
    from server import ffmpeg_tools as ff
    pid = CTX["pid"]
    proj = call("GET", f"/api/projects/{pid}")
    a1 = next(t for t in proj["tracks"] if t["kind"] == "audio")
    a2 = [t for t in proj["tracks"] if t["kind"] == "audio"][1]
    speech = sorted(a1["clips"], key=lambda c: c["start"])
    assert speech, "keine Sprache auf A1"
    total = max(c["start"] + c["dur"] for t in proj["tracks"] for c in t["clips"])
    tone = Path(tempfile.gettempdir()) / "sw_test_ton.wav"
    subprocess.run([ff.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=f=1000:d={total:.2f}:sample_rate=48000",
                    "-af", "volume=0.3", str(tone)], check=True)
    m = call("POST", "/api/media/import", {"path": str(tone)})
    CTX["ton_media"] = m["id"]
    a2["clips"] = [{"id": "tonclip", "mediaId": m["id"], "start": 0, "dur": round(total, 3), "in": 0, "volume": 1}]
    call("PUT", f"/api/projects/{pid}", proj)
    _, j, path = _export_wait(pid)
    try:
        s = speech[0]
        talk = _band_rms(path, s["start"] + 0.3, max(0.3, min(1.0, s["dur"] - 0.6)))
        gaps = [(speech[i]["start"] + speech[i]["dur"], speech[i + 1]["start"]) for i in range(len(speech) - 1)]
        if speech[0]["start"] > 1.5:
            gaps.insert(0, (0.0, speech[0]["start"]))
        g0, g1 = max(gaps, key=lambda g: g[1] - g[0])
        assert g1 - g0 > 1.2, "keine Sprechpause zum Messen"
        quiet = _band_rms(path, g0 + 0.6, min(1.0, g1 - g0 - 0.9))
        assert quiet - talk > 6, f"Musik nicht abgesenkt: Pause {quiet} dB, beim Sprechen {talk} dB"
        # nach dem letzten Satz (Abspann) muss die Musik weiterlaufen – früher brach sie dort ab
        end_talk = speech[-1]["start"] + speech[-1]["dur"]
        assert total - end_talk > 2.5, "kein Platz nach dem letzten Satz"
        after = _band_rms(path, end_talk + 1.0, 1.0)
        assert abs(after - quiet) < 4, f"Musik nach dem letzten Satz weg: {after} dB (Pause: {quiet} dB)"
    finally:
        path.unlink(missing_ok=True)
        tone.unlink(missing_ok=True)


@test
def stimmen_automatisch_und_sprache():
    from server import oneclick, voices, tts
    vl = tts.list_voices()
    figs = [{"id": "a", "stimme_sprache": "de", "aussehen": "Ein Mädchen, sie trägt Zöpfe."},
            {"id": "b", "stimme_sprache": "fa", "aussehen": "Ein alter Mann mit Bart, er lächelt."},
            {"id": "c", "stimme_sprache": "en", "aussehen": "A boy, he wears a cap."},
            {"id": "d", "stimme_sprache": "de"}]
    cast = {"d": {"voice": "de_DE-karlsson-low", "speed": 1.1}}
    assert oneclick.auto_cast(figs, cast, vl) == 3
    lang = {v["id"]: v for v in vl}
    assert lang[cast["a"]["voice"].split(":")[0]]["language"] == "de" and lang[cast["a"]["voice"].split(":")[0]]["gender"] == "f"
    assert lang[cast["b"]["voice"].split(":")[0]]["language"] == "fa" and cast["b"].get("voice_de")
    assert lang[cast["c"]["voice"].split(":")[0]]["language"] == "en"
    assert cast["d"] == {"voice": "de_DE-karlsson-low", "speed": 1.1}          # Vorhandenes bleibt
    # Englische Zeile einer englischen Figur bleibt bei der englischen Stimme; Farsi-Zeile → Farsi-Stimme
    v, _ = voices._voice_for(cast, figs[2], "Look, it's green!")
    assert v == cast["c"]["voice"], v
    v, _ = voices._voice_for(cast, figs[0], "سبز!")
    assert lang[v.split(":")[0]]["language"] == "fa", v
    # Kinder bekommen automatisch eine höhere Stimme
    kid = {"id": "k", "stimme_sprache": "de", "alter": "8 Jahre", "aussehen": "Ein Mädchen."}
    c2 = {}
    oneclick.auto_cast([kid], c2, vl)
    assert c2["k"]["pitch"] == 4


@test
def stimmen_gefuehl_aussprache_tonhoehe():
    from server import voices
    figs = {"m": {"id": "m", "stimme_sprache": "de"}}
    cast = {"m": {"voice": "de_DE-thorsten_emotional-medium", "speed": 1.0}}
    p = voices.line_plan({"figur_id": "m", "text": "Komm her.", "gefuehl": "flüsternd"}, cast, figs)
    assert p["voice"].endswith(":whisper") and p["speed"] == 0.94, p
    p = voices.line_plan({"figur_id": "m", "text": "Na?", "gefuehl": "verschmitzt (Umschrift: flüster)"}, cast, figs)
    assert p["voice"].endswith(":amused"), p                       # Klammer-Zusatz zählt nicht
    cast["m"]["voice"] = "de_DE-thorsten_emotional-medium:angry"   # feste Wahl bleibt
    assert voices.line_plan({"figur_id": "m", "text": "Ja.", "gefuehl": "flüsternd"}, cast, figs)["voice"].endswith(":angry")
    # Aussprache: gesprochen wird der Sprechtext (persische Schrift → Farsi-Stimme), Untertitel bleibt
    cast["m"] = {"voice": "de_DE-thorsten-high", "voice_fa": "fa_IR-amir-medium"}
    p = voices.line_plan({"figur_id": "m", "text": "Grün.", "sprechtext": "گرون"}, cast, figs)
    assert p["text"] == "گرون" and p["voice"] == "fa_IR-amir-medium", p
    p2 = voices.line_plan({"figur_id": "m", "text": "Grün.", "tempo": 1.2}, cast, figs)
    assert p2["speed"] == 1.2 and p2["hash"] != p["hash"]
    # Tonhöhe: Länge bleibt gleich, Probe mit Tonhöhe funktioniert
    r = call("POST", "/api/tts/preview", {"voice": "de_DE-kerstin-medium", "text": "Hallo!", "pitch": 4})
    assert r["url"].endswith(".mp3")
    cast["m"]["pitch"] = 4
    assert voices.line_plan({"figur_id": "m", "text": "Hallo."}, cast, figs)["pitch"] == 4.0


@test
def ein_klick_film():
    pid = CTX["pid"]
    call("POST", f"/api/projects/{pid}/studio/ein-klick", {"quality": "vorschau", "by": "Test"})
    for _ in range(600):
        j = call("GET", f"/api/projects/{pid}/studio/ein-klick")
        if not j["running"]:
            break
        time.sleep(0.5)
    assert not j["error"], j["error"]
    assert [s["state"] for s in j["steps"]] == ["fertig"] * len(j["steps"]) and len(j["steps"]) == 5, j["steps"]
    assert j["progress"] == 1.0 and j["file"]
    assert (j.get("titelbild") or "").startswith("/exports/"), j          # Titelbild kommt automatisch mit
    assert j.get("filmcheck", {}).get("von") == 5, j                          # Film-Check läuft automatisch mit
    path = ROOT / "exports" / Path(j["file"]).name
    try:
        from server import ffmpeg_tools as ff
        info = ff.probe(path)
        assert info["kind"] == "video" and info["has_audio"] and info["duration"] > 3, info
    finally:
        path.unlink(missing_ok=True)
    call("POST", f"/api/projects/{pid}/studio/ein-klick", {"quality": "4k"}, expect=400)


@test
def export_texte_farsi():
    from server import export as ex
    ass = ex.build_ass([({"start": 1, "dur": 2, "text": "سبز شد!\nZeile 2", "style": {"size": 60, "x": 50, "y": 88, "box": True}}, 0)], 1920, 1080, 1.0)
    assert "سبز شد!\\NZeile 2" in ass and "\\pos(960,950)" in ass and ",20,-1" in ass
    assert ex._ass_time(3661.5) == "1:01:01.50" and ex._ass_color("#ff8000") == "&H000080FF"


@test
def leeres_projekt_export_abgelehnt():
    p = call("POST", "/api/projects", {"name": "TEST leer", "format": "1:1"})
    call("POST", f"/api/projects/{p['id']}/export", {"quality": "vorschau"}, expect=400)
    call("DELETE", f"/api/projects/{p['id']}")


@test
def aufraeumen():
    pid = CTX["pid"]
    st = call("GET", f"/api/projects/{pid}/studio")
    for mid in st.get("schnitt", {}).get("medien", {}).values():
        call("DELETE", f"/api/media/{mid}", expect=200)
    if CTX.get("bild_media"):
        call("DELETE", f"/api/media/{CTX['bild_media']}", expect=200)
    if CTX.get("ton_media"):
        call("DELETE", f"/api/media/{CTX['ton_media']}", expect=200)
    if CTX.get("titelbild"):
        CTX["titelbild"].unlink(missing_ok=True)
    call("DELETE", f"/api/projects/{pid}")
    assert not (ROOT / "projects" / f"{pid}.studio.json").exists()
    assert not (ROOT / "projects" / f"{pid}.studio.verlauf").exists()
    call("GET", f"/api/projects/{pid}/studio", expect=404)
    if CTX.get("export"):
        CTX["export"].unlink(missing_ok=True)


# ------------------------------------------------------------ Ergebnis
ok = sum(1 for r in RESULTS if r[1])
print(f"\n{ok}/{len(RESULTS)} Tests bestanden ({sum(r[2] for r in RESULTS):.1f} s)")
sys.exit(0 if ok == len(RESULTS) else 1)
