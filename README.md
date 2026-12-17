# TeamSpeak-Gesetzes-Assistent

Hört mit, was im TeamSpeak gefragt wird, erkennt die Sprache **lokal** (faster-whisper) und zeigt sofort
die Antwort in einem Overlay, das immer im Vordergrund bleibt:

1. **Sofort (unter 1 s nach Ende der Frage):** der Satz aus den Gesetzen, der die Frage beantwortet.
2. **Kurz danach (meist 3–10 s):** eine **kostenlose KI auf deinem eigenen PC** (Ollama mit Gemma 3) formuliert
   daraus eine Antwort **in eigenen Worten**, so wie man sie mündlich sagen würde, z. B. *„Für Wohnungen braucht
   man einen richterlichen Beschluss, nur bei Gefahr im Verzug darf man sofort rein …“*.
   Die Quelle steht klein darunter. Kein Konto, kein Schlüssel, keine Kosten, kein Internet nötig.

Darunter stehen die gefundenen Gesetzesstellen zum Nachlesen.

**Fragen nach einem Paragraphen** („Paragraph 7 StPO“, „Was regelt Artikel 3 GG?“, „§ 12 Absatz 2 StPO“,
„Paragraph 14 der Dienstanweisung“) werden erkannt, auch mit ausgeschriebenen Zahlen („Paragraph sieben“).
Dann zeigt das Programm den **ganzen Paragraphen** mit allen Absätzen, und die KI erklärt in 2–4 Sätzen, was er regelt.
Bei einem ganzen Strafkatalog-Kapitel („Paragraph 3 StGB“) stehen die Taten mit ihren Strafen **genau aus dem
Gesetz** da, ohne KI, damit keine Zahl verdreht wird.

## Installieren (einmalig)
**`setup.bat` doppelklicken.** Das Skript erledigt alles:
- installiert Python, falls es fehlt (danach `setup.bat` noch einmal starten),
- installiert alle Pakete, bei einer NVIDIA-Grafikkarte zusätzlich die GPU-Beschleunigung,
- installiert **Ollama** und lädt das KI-Modell (einmalig ca. 3 GB),
- lädt alle Gesetze von gov.gvmp.de und aus dem Ordner `gesetze\`.

### Lokale KI
- Läuft am besten mit einer NVIDIA-Grafikkarte ab 6 GB. Ohne läuft sie auf dem Prozessor, dann deutlich langsamer.
- Ollama muss laufen (startet normalerweise automatisch mit Windows, Lama-Symbol im Infobereich).
- Läuft Ollama nicht, zeigt das Programm nur die Gesetzesstelle.
- Die KI ist klein und kann sich vertun. Bei wichtigen Zahlen kurz mit der Gesetzesstelle darunter vergleichen.

## Starten
**`start.bat` doppelklicken.**

- Das Programm hört automatisch das **Windows-Standard-Wiedergabegerät** mit. Wechselst du das Standardgerät,
  zieht es nach. In TeamSpeak unter *Optionen → Wiedergabe* muss das Gerät auf **„Standard“** stehen.
- **Pause / Weiter per Taste** (Standard `Strg + Alt + P`). Die Taste funktioniert auch, wenn das Spiel im Vordergrund ist.
  Ein tiefer Ton bedeutet pausiert, ein hoher Ton bedeutet, das Programm hört wieder zu.
  **Eigene Taste festlegen:** im Overlay auf **„⌨ Taste“** klicken und die gewünschte Taste oder Kombination drücken
  (z. B. F9, Pause, Strg+Shift+X; Esc = keine Taste). Die Wahl wird gespeichert.
- Unten im Overlay kannst du eine Frage auch eintippen und Enter drücken.
- Das Spiel im Modus **Randloses Fenster** laufen lassen, damit das Overlay sichtbar bleibt.
- Beim ersten Start wird das Sprachmodell geladen: mit NVIDIA-Karte ca. 1,6 GB, ohne ca. 500 MB.

## Was eine Tat schon enthält
Im Strafkatalog steht bei vielen Taten „Enthält bereits § …“. Das Programm nennt dazu die **Namen** der
enthaltenen Taten, nicht nur die Nummern, zum Beispiel: *„Mit drin ist schon: Besitz einer illegalen Waffe und/oder Munition
(§ 2 Abs. 3 StGB).“* Sind es viele, werden 3 mit Namen genannt und der Rest nur gezählt. Auf die Frage „Was beinhaltet …?“
kommt die Antwort sofort und genau aus dem Strafkatalog, ohne KI.

## Die KI lernt dazu (Gedächtnis)
Das Programm merkt sich jede Frage und die Antwort der KI. Neben der Antwort gibt es zwei Knöpfe:

- **👍 gut:** Die Antwort wird gemerkt. Kommt die Frage wieder, auch anders formuliert, steht sie **sofort** da,
  ohne KI und ohne Wartezeit. Das geht auch, wenn die KI aus ist.
- **👎 schlecht:** Die KI versucht es sofort nochmal anders und schaut dafür mehr Gesetzestext an. Die schlechte
  Antwort bekommt sie als Negativbeispiel mit, damit sie den Fehler nicht wiederholt.

Ohne Bewertung lernt das Programm auch: Wird eine Frage 3-mal gestellt und nie mit 👎 bewertet, gilt die Antwort als
bewährt und kommt ab dann sofort. Gute Antworten nimmt die KI außerdem als Vorbild für ähnliche Fragen zum selben
Gesetz („🧠 mit Gelerntem“).

Tipp: Vor der Prüfung die typischen Fragen einmal eintippen und bewerten. In der Prüfung kommen sie dann sofort.

Ändert sich ein Gesetz (`update_gesetze.bat`), werden die alten Antworten dazu verworfen. Das Gedächtnis liegt in
`%APPDATA%\GesetzesAssistent\gedaechtnis.json`. Zum Zurücksetzen diese Datei löschen. Sie wird nicht mit
weitergegeben.

## Leistung beim Spielen
Das Programm erkennt den PC beim Start und wählt selbst eine **Leistungsstufe**. Sie steht oben im Overlay,
z. B. „Leistungsstufe mittel · GTX 1660 (6 GB)“.

| Stufe | Wann | Spracherkennung | KI-Antworten |
|---|---|---|---|
| stark | NVIDIA ab 8 GB | auf der Grafikkarte (0,3 GB) | halb auf der Grafikkarte (1,8 GB) |
| mittel | NVIDIA 4–8 GB | kleineres Modell auf der Grafikkarte (0,2 GB) | kleiner Teil auf der Grafikkarte (ca. 1,2 GB) |
| cpu | keine NVIDIA (z. B. AMD-Karte), aber ab 6 Kernen + 12 GB RAM | genaueres Modell auf 4 Prozessorkernen | **aus** (einschaltbar; eine AMD-Karte darf die KI nutzen) |
| schwach | keine oder kleine NVIDIA | auf 2 Prozessorkernen | **aus** (über den Knopf einschaltbar, dann langsam) |

In allen Stufen gilt:
- Die KI startet **nur bei echten Fragen**, nicht bei jedem Satz im TeamSpeak.
- Alles läuft mit niedriger Priorität, das Spiel hat Vorrang.
- 10 Minuten nach der letzten Frage wird die KI aus dem Speicher genommen.
- **Knopf „🤖 KI an/aus“:** Ruckelt das Spiel, die KI ausschalten. Dann stehen nur noch die Gesetzesstellen da, und
  das Programm braucht fast keine Leistung mehr.

Läuft es trotzdem nicht flüssig, eine Stufe tiefer erzwingen, z. B. `start.bat --leistung schwach`.

**Spracherkennung:** Die Spracherkennung läuft nur auf NVIDIA-Karten, sonst auf dem Prozessor. Verhörte Gesetzeswörter („Beweiführung“, „Untersuchung Haft“) werden mit den Wörtern aus den Gesetzestiteln korrigiert. Wird die Paragraphen-Nummer falsch verstanden, erkennt das Programm den Paragraphen an seinem Titel („Paragraph A, Globale Durchsuchungsbeschlüsse“ → § 11 StPO).
Ohne Spiel geht es am schnellsten mit `start.bat --leistung voll`.

**Pause-Taste:** Keine normale Buchstaben- oder Zahlentaste wählen (z. B. „1“). Die geht sonst im Spiel und im Chat
nicht mehr. Besser eine F-Taste oder Strg/Alt + Taste.

## Gesetze aktualisieren
Nach Gesetzesänderungen `update_gesetze.bat` doppelklicken.
Eigene Dokumente (Dienstanweisung, Fuhrparkregelung …) als `.txt` in den Ordner `gesetze\` legen:
Überschriften als `§ 01 Titel`, Unterpunkte als `1.1 …` oder `Abs. 1 …`.

## Optionen (für start.bat, z. B. `start.bat --hotkey f9`)
| Option | Bedeutung |
|---|---|
| `--leistung schwach` | Stufe erzwingen: `schwach`, `cpu`, `mittel`, `stark` oder `voll` (Standard `auto`) |
| `--live` | Frage schon während des Sprechens anzeigen (im Spielmodus sonst aus) |
| `--model large-v3-turbo` | genauere Spracherkennung (+0,6 GB Grafikspeicher) |
| `--ai-model gemma3:12b` | anderes Ollama-Modell (vorher `ollama pull …`); größer = besser, braucht mehr Grafikspeicher |
| `--no-ai` | keine KI-Antwort, nur die Gesetzesstelle |
| `--silence 0.8` | länger warten, falls Fragen mittendrin abgeschnitten werden (Standard 0.5 s) |
| `--vad 0.7` | strenger, falls Geräusche als Sprache erkannt werden; `0.3` = empfindlicher, falls leise Stimmen fehlen (Standard 0.5) |
| `--font 15` `--geometry 600x700+1300+50` `--alpha 0.85` | Aussehen und Position des Overlays |
| `--device 48` | nur falls TeamSpeak über ein **anderes** Gerät als das Standardgerät läuft (Nummern: `--list-devices`) |

## An andere weitergeben (eine Datei, automatische Updates)
1. `setup_erstellen.bat` doppelklicken. Bei der Frage nach der Dienstanweisung **j** nur für FIB-Mitglieder.
2. Die eine Datei **`Gesetzes-Assistent-Setup.bat`** verschicken.
3. Der Empfänger macht einen Doppelklick darauf, mehr nicht. Die Datei
   - lädt das Programm herunter (immer die neueste Version),
   - installiert Python, Bibliotheken, die lokale KI (ca. 3 GB) und die Gesetze,
   - legt „Gesetzes-Assistent“ auf dem Desktop an.

   Das dauert beim ersten Mal 10–20 Minuten. Installiert wird nach `%LOCALAPPDATA%\GesetzesAssistent\app`,
   Admin-Rechte braucht man nicht.

**Deinstallieren / Reparieren:** Die Setup-Datei einfach nochmal starten. Ist das Programm schon installiert, fragt sie:
**D** = alles löschen (Programm, Einstellungen, Gedächtnis, Spracherkennungs-Modelle, Verknüpfung; die KI auf Nachfrage),
**R** = reparieren bzw. auf den neuesten Stand bringen (Einstellungen und Gedächtnis bleiben). Nach dem Löschen
installiert ein erneuter Start der Setup-Datei alles wieder.

**Updates:** Bei jedem Start schaut das Programm, ob es eine neue Version gibt, und installiert sie von selbst.
Die Gesetze werden alle 3 Tage neu von gov.gvmp.de geladen. Ohne Internet startet einfach die vorhandene Version.

**Neue Version veröffentlichen (nur der Ersteller):** `veroeffentlichen.bat` doppelklicken und kurz eingeben, was neu
ist. Alle Nutzer bekommen das Update beim nächsten Start.

**Was öffentlich auf GitHub liegt:** nur der Programmcode. Die Dienstanweisung, die anderen internen Texte aus
`gesetze\`, `laws.json` und das Gedächtnis kommen **nie** hoch (`.gitignore`, und `release.py` bricht zusätzlich
ab, falls doch etwas davon dabei wäre). Die internen Texte stecken nur in der Setup-Datei, die du selbst verschickst.

## Datenschutz
Alles läuft auf deinem PC: Spracherkennung und KI sind lokal. Der Ton wird nur im Arbeitsspeicher verarbeitet und
nicht gespeichert. Ins Internet geht nur das Laden der Gesetze von gov.gvmp.de und die Update-Prüfung bei GitHub. Dabei wird nichts
von dir gesendet, es werden nur Dateien abgerufen. Das Gedächtnis bleibt auf deinem PC.
