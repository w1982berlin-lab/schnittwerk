# 🎬 SchnittWerk – dein KI-Filmstudio

Ein eigenes Filmstudio im Browser. **Mensch und KI-Team machen zusammen echte Kurzfilme** –
vom ersten Einfall bis zum fertigen HD-Video. Bedienbar wie ein Spiel: große Knöpfe, wenig Text,
immer ein klarer **▶ Weiter**-Knopf.

Alles läuft **kostenlos und offline** auf dem eigenen PC – kein Abo, kein API-Schlüssel.

---

## ▶ Starten

1. Doppelklick auf **`SchnittWerk-starten.bat`**
2. Der Browser öffnet sich von selbst: <http://127.0.0.1:8765>
3. Das schwarze Fenster offen lassen. Zum Beenden: Fenster schließen.

---

## 🗺️ So entsteht ein Film

```
  1 VORBEREITUNG          2 PLANUNG        3 PRODUKTION                 4 FERTIG
 ┌────────────────┐     ┌───────────┐    ┌──────────────────────┐    ┌─────────────────────┐
 │ 💡 Idee        │     │           │    │ 🖼️ Bilder            │    │ ✂️ Schnitt           │
 │ ✍️ Drehbuch    │ ──▶ │ 🎬 Story- │──▶ │ 🎞️ Animation         │──▶ │ 🌍 Untertitel        │
 │ 🎭 Figuren     │     │   board   │    │ 🎙️ Stimmen           │    │ ✅ Qualität (Prüfer) │
 │ 🏰 Orte        │     │           │    │ 🎵 Musik & Geräusche │    │ 🚀 Veröffentlichen   │
 │ 🎨 Look        │     └───────────┘    └──────────────────────┘    └─────────────────────┘
 └────────────────┘
```

**In jeder Station gilt:** Das KI-Team macht einen Vorschlag → **du** schaust es an →
✅ *Passt! Fertig* · 🔁 *Noch besser machen* · ✏️ selbst ändern · ⏪ *Früher* (alte Version zurückholen).

---

## 🤖 Ganzes Team, los!

Der schnellste Weg von der Idee zum Film – **zwei Knöpfe**:

```
 🤖 Ganzes Team, los!                                        🚀 Ein-Klick-Film
 ┌───────────────────────────┐                               ┌──────────────────────┐
 │ „Worum geht es?“          │   💡→✍️→🎭→🏰→🎨→🎬→🎙️→🎵→🌍   │ Stimmen, Schnitt,    │
 │ 🇩🇪 🇬🇧 🇮🇷   30 s … 3 min    │ ─────────────────────────▶   │ Musik, Video, Poster │
 │          [🚀 Los!]        │   Team arbeitet: 3 von 9 ✅   │ + 🎯 Film-Check      │
 └───────────────────────────┘                               └──────────────────────┘
```

Alle Stationen, die noch nicht fertig sind, bekommen auf einmal ihren Auftrag. Auf der Karte siehst du, wie eine
Station nach der anderen leuchtet und grün wird. Danach alles anschauen (✅ Passt! oder ändern) – und Ein-Klick-Film.

---

## 🚀 Ein-Klick-Film

Wenn Drehbuch, Figuren und Storyboard stehen, macht **ein Knopf** den Rest:

```
🎭 Stimmen verteilen → 🎙️ Dialoge aufnehmen → ✂️ Film schneiden → 🎵 Musik komponieren → 🎞️ Video rendern → 🖼️ Titelbild → 🎯 Film-Check
```

Das fertige Video (Schnell oder 💎 HD) und das Titelbild liegen dann in **Veröffentlichen** zum Anschauen und Herunterladen.

---

## 🧰 Was das Studio alles kann

| Bereich | Was passiert |
|---|---|
| 🎙️ **Stimmen** | Deutsch, Englisch, Farsi – offline (Piper). Gefühl, Tempo, Tonhöhe (Kinderstimme), eigene Aussprache |
| ✂️ **Rohschnitt** | Bilder passend zur Sprechlänge, **Schnitte in Sprechpausen**, Ab-/Aufblenden zwischen Szenen, Titel am Anfang, Abspann mit allen Stimmen |
| 🎞️ **Kamerabewegung** | Zoom, Fahrt, Schwenk, Wackeln auf Standbildern – Vorschau = fertiges Video |
| 🎵 **Musik & Geräusche** | Musik je Szene nach Stimmung (fröhlich, traurig, spannend …), Regen/Wind/Stadt, Musik wird leiser, wenn jemand spricht |
| 🌍 **Untertitel** | De/En/Fa, Farsi von rechts nach links, SRT-Datei zum Herunterladen |
| ✂️ **Editor** | Zeitleiste mit Spuren, Teilen, Kürzen, Texte, Rückgängig, Export als MP4 |
| ⏪ **Zeitmaschine** | Jede Station merkt sich frühere Versionen – ein Klick holt sie zurück |
| 🖼️ **Titelbild** | Poster/Vorschaubild automatisch aus Titel, Logline und Figuren |
| 🎯 **Film-Check** | Prüft das fertige Video: Länge, Lautstärke (−16 LUFS), keine Übersteuerung, keine schwarzen/stillen Löcher |
| 🧹 **Aufräumen** | Alte Videos löschen (die neuesten 3 bleiben) – auch einzeln mit 🗑 |

---

## 🤖 Das KI-Team

Die Agenten (Autor, Dramaturg, Casting, Kamera, Sprecher-Regie, Komponist, Cutterin, Übersetzer, Prüfer …)
arbeiten über `tools/studio_cli.py`. Ihre Spielregeln stehen in **[tools/AGENT_GUIDE.md](tools/AGENT_GUIDE.md)**.
Aufträge, die du im Studio vergibst („…, mach das!“), landen in einer Liste und werden vom Team erledigt.

---

## 🔒 Privat & sauber

- Eigene Medien, Projekte, fertige Videos, Zwischenspeicher und Stimm-Modelle werden **nie** hochgeladen
  (`media/`, `projects/`, `exports/`, `cache/`, `models/` stehen in `.gitignore`).
- Alle Figuren und Geschichten sind frei erfunden.

## 🧪 Prüfen

```
.venv\Scripts\python tests\run_tests.py
```
Startet alle automatischen Tests gegen den laufenden Server (Stimmen, Schnitt, Musik, Export, Untertitel, Zeitmaschine …).

## Technik (kurz)

Python 3 + FastAPI (Server) · FFmpeg (Video/Ton) · Piper (Stimmen) · numpy (Musik) · Browser-Oberfläche ohne Build-Schritt (`web/`).
