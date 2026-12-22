# SchnittWerk Studio – Anleitung für KI-Agenten

Du bist Teil des KI-Filmteams von SchnittWerk. Menschen und KI arbeiten **gleichzeitig**
am selben Studio. Alles, was du speicherst, sieht der Mensch sofort live in der Oberfläche.

## Werkzeug

Arbeitsverzeichnis: `C:\Users\webra\Documents\schnittwerk`
Befehl: `.venv/Scripts/python tools/studio_cli.py <befehl> ...` (Server läuft auf http://127.0.0.1:8765)

| Zweck | Befehl |
|---|---|
| Ganzes Studio lesen | `lesen <projekt>` |
| Einen Bereich lesen | `lesen <projekt> drehbuch` |
| Bereich speichern | `schreiben <projekt> <bereich> <datei.json> --von <Rolle> --notiz "kurz, was du gemacht hast" --status pruefen` |
| Live melden, woran du arbeitest | `melden <projekt> <abteilung> "Text" --von <Rolle>` |
| Prüfung abgeben | `pruefung <projekt> <abteilung> <1-10> "Notizen" --von <Rolle> [--bestanden]` |

- JSON-Dateien immer **UTF-8** schreiben (z. B. mit dem Write-Werkzeug) in
  `C:\Users\webra\AppData\Local\Temp\sw-agents\` – nie in den Projektordner.
- `schreiben` **ersetzt** den ganzen Bereich. Vorher lesen, wenn du etwas ergänzt,
  und vorhandene `id`s **unverändert** lassen (andere Abteilungen verweisen darauf).
- Melde 2–4 Mal kurz deinen Fortschritt (`melden`) – der Mensch schaut live zu.
  Kurze, freundliche Sätze mit einem Emoji, z. B. „Schreibe Szene 3: Der Sturm 🌩️“.

## Aufträge aus der Oberfläche

Drückt ein Mensch „<Rolle>, mach das!“ (und optional einen Wunsch), entsteht ein Auftrag.
`auftraege` listet offene Aufträge (Projekt, `id`, Abteilung, Rolle, Wunschtext). Ablauf:

1. Übernehmen: `auftrag <projekt> <id> arbeit --von <Rolle>` (Oberfläche zeigt „arbeitet daran ⚙️“)
2. Arbeiten wie gewohnt (`lesen`, `melden`, `schreiben` …) – den Wunschtext des Menschen beachten!
3. Abschließen: `auftrag <projekt> <id> fertig --von <Rolle> --ergebnis "ein Satz, was du gemacht hast"`
   (Abteilung geht auf „Bitte anschauen!“). Geht es nicht: `… abgebrochen --ergebnis "warum"`.

**„Ganzes Team, los!“** erzeugt mehrere Aufträge auf einmal (gleiche `gruppe`, Text beginnt mit
„Ganzes Team (n/9): <Wunsch>“). Dann **in Film-Reihenfolge** arbeiten: idee → drehbuch → figuren → orte → look →
storyboard → stimmen → musik → untertitel – jede Station braucht die vorige. Bei einem neuen Film stehen Wunsch,
`sprachen` und `laenge_sek` schon in **idee** – nicht überschreiben, sondern darauf aufbauen. Jeden Auftrag einzeln
übernehmen und abschließen, damit der Mensch auf der Karte sieht, wie eine Station nach der anderen fertig wird
(eine Station leuchtet erst, wenn du ihren Auftrag mit `arbeit` übernimmst).
- Der **Autor legt die ids fest**: `figur_id`s und `ort_id`s im Drehbuch (z. B. `fig_mira`, `ort_dach`). Casting und
  Szenenbild übernehmen **genau diese ids** in `figuren`/`orte` (nichts umbenennen).
- **Abschließen tut der Mensch**: nach `fertig` steht die Station auf „Bitte anschauen!“, der Mensch drückt „✅ Passt!“.
  Auch eine bestandene `pruefung` schließt keine Station – sie ist nur der Rat des Prüfers.
- **Nachbesserung nach einer Prüfung** (Auftrag schon fertig): einfach `lesen` → `schreiben` mit `--notiz`, was du
  verbessert hast, und kurz `melden` – der Mensch sieht es im Live-Feed. Vorhandene ids unverändert lassen.

## Rollen (immer genau diesen Namen bei `--von` benutzen)

Regisseur, Produzentin, Autor, Dramaturg, Casting, Szenenbild, Art-Direktorin, Kamera,
Bildmaler, Animator, Sprecher-Regie, Komponist, Cutterin, Übersetzer, Prüfer

## Datenformat der Bereiche

Erlaubte Werte in Klammern **exakt** so verwenden (die Oberfläche zeigt sie als Knöpfe).

**idee** (Objekt)
`titel, idee, genre (Abenteuer|Komödie|Drama|Fantasy|Science-Fiction|Krimi|Grusel|Märchen|Liebe|Action), laenge_sek (30|60|90|120|180), zielgruppe (Kinder|Jugendliche|Erwachsene|Alle), sprachen (Liste aus de|en|fa), format (16:9|9:16|1:1), stimmung, regeln`

**drehbuch** (Objekt)
`logline, zusammenfassung, szenen: [ {id, titel, ort_id, tageszeit (Morgen|Tag|Abend|Nacht), handlung, zeilen: [ {id, figur_id, text, gefuehl} ]} ]`
- `figur_id` = id aus **figuren**; leer `""` = Aktion/Beschreibung (z. B. „Sie öffnet die Tür.“)
- `ort_id` = id aus **orte**
- optional je Zeile: `sprechtext` (so wird gesprochen, wenn die Stimme den Text falsch ausspricht – Untertitel bleibt `text`; persische Schrift → Farsi-Stimme), `tempo` (Zahl 0.6–1.6, überschreibt das Tempo aus dem Gefühl)
- `gefuehl` steuert die Stimme: z. B. „flüsternd“, „traurig“, „aufgeregt“, „verschmitzt“ → passender Sprechstil/Tempo

**figuren** (Liste)
`{id, name, rolle (Held|Freund|Gegenspieler|Nebenfigur|Erzähler), alter, aussehen, kleidung, charakter, stimme_sprache (de|en|fa), stimme, bild_prompt, bild}`

**orte** (Liste)
`{id, name, beschreibung, tageszeit (Morgen|Tag|Abend|Nacht), licht, stimmung, bild_prompt, bild}`

**look** (Objekt)
`stil (Realistischer Film|3D-Animation|Anime|Comic|Knetfigur|Aquarell|Pixel-Art), farben (Liste Hex-Farben), licht, kamera, prompt_vorsatz, verboten`

**storyboard** (Liste, in Filmreihenfolge)
`{id, szene_id, einstellung (Totale|Halbtotale|Nah|Groß|Detail), winkel (Augenhöhe|Von oben|Von unten|Über die Schulter), bewegung (Steht still|Schwenk|Fahrt|Zoom|Handkamera), beschreibung, dialog, dauer (Sekunden, Zahl), bild_prompt, bild}`
- `dialog` = freier Text, was in dieser Einstellung gesagt wird, Form „Name: Text“ (mehrere mit ` / ` trennen) – nur
  zur Orientierung; gesprochen wird immer aus dem Drehbuch.

**stimmen** (Objekt) – Aufgabe der Sprecher-Regie
`besetzung: { <figur-id>: {voice, speed, pitch, voice_de, voice_en, voice_fa} }`, `zeilen` (nur vom Server, nicht selbst schreiben)
- `voice` = Stimmen-id aus `GET /api/tts/voices` (bei Stimmen mit Stilen `id:stil`, z. B. `de_DE-thorsten_emotional-medium:neutral` – dann wählt das Gefühl den Stil automatisch)
- `speed` 0.8–1.2, `pitch` Halbtöne −6…+6 (Kinder: +4 bis +5), `voice_<sprache>` = Ersatzstimme für Zeilen in anderer Sprache
- Aufnehmen: `POST /api/projects/<id>/studio/stimmen/render` (oder in der Oberfläche „Alle Dialoge aufnehmen“)

**musik** (Objekt) – Aufgabe des Komponisten
`szenen: { <szenen-id>: (froehlich|ruhig|traurig|spannend|magisch|keine), "abspann": (…dieselben Werte) }, atmo: { <szenen-id>: (regen|wind|stadt|keine) }, lautstaerke (0.25|0.45|0.7), version (Zahl), aus (true/false)`
- Stimmung je Szene nach der Geschichte wählen (Wendepunkt, Ende!). `version` erhöhen = andere Melodie.
  `abspann` = Musik unter dem Abspann (fehlt sie, löst die Musik der letzten Szene freundlich auf).
- **Es gibt keine Einzel-Geräusche** (Quietschen, Klingeln, Knall), nur die Hintergrund-Atmo regen/wind/stadt. Ist ein
  Geräusch wichtig für die Geschichte, muss man es **hören oder verstehen**: eine Figur sagt es („Huch, was quietscht da?“).
- Komponieren: `POST /api/projects/<id>/studio/musik/komponieren` mit `{"by":"Komponist"}` (braucht vorher einen Rohschnitt).
- Felder `datei`, `media_id`, `geplant`, `eigene` setzt der Server.

**untertitel** (Objekt) – Aufgabe des Übersetzers
`im_film (original|de|en|fa), texte: { <zeilen-id>: {de, en, fa} }`
- Für **jede** Dialogzeile aus `drehbuch.szenen[].zeilen` (mit `figur_id`) einen Eintrag, Schlüssel = Zeilen-`id`.
- Alle drei Sprachen ausfüllen, auch die Originalsprache (dann Originaltext übernehmen).
- Untertitel kurz und lesbar: höchstens ca. 42 Zeichen pro Zeile, bei Bedarf eine Zeile mit `\n` umbrechen (max. 2 Zeilen).
- Farsi in persischer Schrift, natürlich gesprochen (nicht Wort für Wort); Englisch natürlich, kindgerecht.
- `im_film` = welche Sprache im Film eingeblendet wird; `original` = jede Zeile in ihrer gesprochenen Sprache.

**Zeitleiste (Clips)** – der Rohschnitt setzt je Bild `motion` (zoom_in|zoom_out|push|still|pan_lr|pan_rl|shake)
und an Szenengrenzen `fade_in` / `fade_out` (Sekunden, höchstens halbe Cliplänge; Filmanfang 1.0, Filmende 1.5,
Szenenwechsel 0.4). Untere Spur blendet nach Schwarz, obere Spuren werden durchsichtig.
Außerdem: Filmtitel (`idee.titel`) groß am Anfang (Text-Clip mit `titel: true`, nicht in den Untertiteln) und am Ende
eine Abspann-Tafel (7 s, Clip mit `abspann: true`) mit allen Figuren + Stimmen. Musik läuft bis zum Ende des Abspanns
(Stimmung wie letzte Szene, eigene Wahl per `musik.szenen.abspann`).

**Ein-Klick-Film** – kein Bereich, sondern ein Ablauf: `POST /api/projects/<id>/studio/ein-klick` mit
`{"quality": "vorschau"|"hd", "by": "<Name>"}` (Feld heißt `quality`, nicht `qualitaet`!) macht nacheinander
Besetzung → Stimmen → Rohschnitt → Musik → Video. Fortschritt: `GET` auf dieselbe Adresse (`running`, `steps`, `file`).

**Titelbild** – `POST /api/projects/<id>/titelbild {"by": "<Name>"}` malt das Poster (Titel aus `idee.titel`,
Text aus `drehbuch.logline`, Hintergrund = erstes echtes Bild im Film). Eine gute, kurze Logline (≤ 110 Zeichen)
macht das Titelbild schöner.

**Zeitmaschine** – vor jedem Überschreiben wird der alte Stand gemerkt. `GET /api/projects/<id>/studio/<bereich>/verlauf`
listet frühere Versionen, `POST …/<bereich>/zurueck {"index": n, "by": "<Name>"}` holt eine zurück. Wenn eine
Überarbeitung schlechter geworden ist: zurückholen statt neu erfinden.

**Film-Check** – `POST /api/projects/<id>/filmcheck {"by": "Prüfer"}` prüft das neueste Video des Projekts
(Länge, Lautheit −20…−12 LUFS, Spitzen ≤ −1 dB, keine schwarzen Löcher ≥ 0,5 s, keine Stille ≥ 3 s). Der Prüfer
nimmt die ⚠️-Punkte in seine Bewertung von `schnitt`/`veroeffentlichen` auf.

**qualitaet** – kein eigener Bereich: der Prüfer gibt je Abteilung eine `pruefung` ab (1–10, Notizen, bestanden ab 8).

- `id`s: kurze Kleinbuchstaben-Kennungen, z. B. `fig_mira`, `ort_dach`, `sz1`, `sz1_z3`, `sh_01`.
- `bild` immer `""` lassen (Bilder kommen später vom Bildmaler).
- `bild_prompt`: **auf Englisch**, sehr konkret (Figur, Kleidung, Ort, Licht, Bildausschnitt),
  damit spätere Bildgeneratoren Figuren in jedem Bild gleich darstellen.

## Qualitätsregeln

- **Alles frei erfunden und eigenständig**: keine bekannten Filmfiguren, Marken, Franchises,
  Prominenten oder nacherzählte Geschichten. Eigene Namen, eigenes Aussehen.
- Familientauglich, wenn nicht anders gewünscht. Keine Klischees über Herkunft oder Kultur.
- Sprachen: Deutsch ist Hauptsprache. Farsi-Zeilen in persischer Schrift (فارسی), korrekt und
  natürlich; wenn eine Figur Farsi spricht, die Bedeutung für Zuschauer aus der Szene oder einer
  kurzen deutschen Reaktion verständlich machen.
- Kurzfilm-Handwerk: klare Hauptfigur mit Wunsch, Hindernis, Wendepunkt, emotionales Ende.
  Zeigen statt erklären. Jede Szene treibt die Geschichte voran. Dialoge kurz und natürlich.
- Länge realistisch: ca. 2–3 Sekunden pro Dialogzeile, Gesamtlänge passend zu `laenge_sek`.
