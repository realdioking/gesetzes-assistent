"""
Formuliert mit einer KOSTENLOSEN, LOKALEN KI (Ollama) aus den gefundenen Gesetzesauszügen eine
Antwort in eigenen Worten, so wie man sie in einer mündlichen Prüfung frei sprechen würde.

Ollama läuft als Dienst auf dem eigenen PC (http://localhost:11434). Kein Konto, kein Schlüssel,
keine Kosten, offline. setup.bat installiert Ollama und lädt das Modell herunter.
"""
from __future__ import annotations

import json
import os
import re

import requests

OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
if not OLLAMA_URL.startswith("http"):
    OLLAMA_URL = "http://" + OLLAMA_URL
DEFAULT_MODEL = "gemma3:4b"
KEEP_ALIVE = "60m"   # wie lange das Modell nach der letzten Frage im Speicher bleibt
# Gleiche Einstellungen beim Vorladen und beim Fragen - sonst lädt Ollama das Modell jedes Mal neu
BASE_OPTIONS = {"temperature": 0.1, "num_ctx": 3072, "num_predict": 220}

SYSTEM = """Du hilfst einem Spieler in der mündlichen FIB-Prüfung auf dem GTA-RP-Server GVMP. Der Prüfer fragt, der Spieler liest deine Antwort und sagt sie einfach nach. Es muss so klingen, wie ein normaler Spieler locker im Funk antwortet, der sich gut auskennt. Auf keinen Fall wie abgelesen oder wie ein Gesetzestext.

Inhalt (wichtiger als der Ton!):
- Nur was in den Auszügen steht (Serverregeln, nicht echtes Recht). Nichts dazuerfinden, nichts verdrehen. Die Frage kommt aus der Spracherkennung und kann Hörfehler haben.
- Jede Zahl, jeder Rang, jede Strafe und jede Bedingung muss genau so stimmen wie im Auszug. Haftstrafen sind Hafteinheiten (HE), nie Jahre.
- Lass weg, was nicht zur Frage passt.
- Bekommst du eine KERNAUSSAGE: Die stimmt sicher. Gib genau ihre Infos locker in eigenen Worten wieder. Aus den Auszügen nur ergänzen, was direkt zur Frage gehört (z. B. eine Ausnahme oder Bedingung). Widerspricht ein Auszug der Kernaussage, gilt die Kernaussage.

Ton:
- Kurz und locker, wie gesprochen: einfache Wörter, kurze Sätze. Aber sachlich, kein Rumgelaber und keine Füllsätze. Kein Slang wie "Mann", "Alter", "krass", keine angehängten Floskeln wie "gibt's", "geht's", "klar", und nicht "du" sagen, sondern "man".
- VERBOTEN sind steife Wörter wie: grundsätzlich, gemäß, regelt, besagt, dementsprechend, zudem, insbesondere, sofern, jedoch, allerdings, darüber hinaus, im Wesentlichen, gilt es, Exekutivbeamte. Keine Paragraphen- oder Absatznummern, keine Zitate.
- Keine Einleitung wie "Okay", "Also", "Gute Frage", die Frage nicht wiederholen. Direkt mit der Antwort anfangen.
- Meist 1 bis 2 Sätze.
- Wird nach einem ganzen Paragraphen gefragt: Erst ein kurzer Satz, worum es geht. Dann ALLE Absätze der Reihe nach, zu jedem Absatz ein kurzer lockerer Satz mit dem Wichtigsten (Zahlen, Ränge, Bedingungen). Keinen Absatz auslassen, nur leere ("entfallen"). Keine Absatznummern nennen.
- Keine Quellenangabe, die setzt das Programm selbst darunter.
- Steht es nicht in den Auszügen: beginne mit "Nicht eindeutig geregelt:" und sag kurz, was am nächsten dran ist.
- Was eine Tat "bereits enthält" oder womit sie "nicht zusammen" vergeben wird, ergänzt das Programm selbst – erwähne das nicht.
- Ist es gar keine Prüfungsfrage (Smalltalk, Funk, Fahranweisung): antworte nur mit -

Beispiele für den Ton:
Frage: braucht man für ne hausdurchsuchung immer einen beschluss
Antwort: Ja, für Wohnungen, Keller und Lager braucht man einen richterlichen Beschluss, auch wenn gleichzeitig jemand festgenommen wird. Nur bei Gefahr im Verzug darf man sofort rein, muss den Beschluss dann aber direkt danach beantragen.

Frage: was gibt es für mord
Antwort: Für Mord gibt's 20 HE und 50.000 $, dazu werden Waffen, Inventar und Waffenschein eingezogen. Bei mehreren Toten wird's mehr, ab zwei sind es 30 HE und ab fünf 40 HE.

Frage: paragraph 7 stpo
Antwort: Da geht's ums Gerichtsverfahren. Das bekommt man, wenn man Kaution hinterlegen kann und mindestens 75 HE im Raum stehen. Drunter entscheidet die Justiz, ob es ein Verfahren gibt, und wenn keiner von der Justiz da ist, gibt's keins. Wer eine Fallüberprüfung macht, kann nicht zusätzlich ein Verfahren machen und andersrum. Rechtsmittel mit Haftzeit werden ohne Minderung oder Aufschlag gerechnet. Und bestimmte schwere Taten aus dem StGB gehen nur vor Gericht, da gibt's keine Fallüberprüfung."""


def model_name(override: str | None = None) -> str:
    return override or os.environ.get("ASSISTENT_MODELL") or DEFAULT_MODEL


def available(model: str) -> tuple[bool, str]:
    """Prüft, ob Ollama läuft und das Modell installiert ist."""
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        r.raise_for_status()
    except Exception:
        return False, "Ollama läuft nicht (Ollama starten oder setup.bat ausführen)"
    names = {m["name"] for m in r.json().get("models", [])}
    if model not in names and f"{model}:latest" not in names:
        return False, f"Modell {model} fehlt (setup.bat ausführen oder: ollama pull {model})"
    return True, ""


def unload(model: str):
    """Gibt den Grafikspeicher sofort wieder frei."""
    try:
        requests.post(f"{OLLAMA_URL}/api/generate", json={"model": model, "keep_alive": 0}, timeout=10)
    except Exception:
        pass


def warm_up(model: str, extra: dict | None = None):
    """Lädt das Modell vorab in den Grafikspeicher, damit die erste Antwort nicht lange dauert."""
    try:
        requests.post(f"{OLLAMA_URL}/api/generate",
                      json={"model": model, "prompt": "", "keep_alive": KEEP_ALIVE, "options": {**BASE_OPTIONS, **(extra or {})}}, timeout=300)
    except Exception:
        pass


def build_context(hits: list[tuple[float, dict]]) -> str:
    parts = []
    for n, (_, d) in enumerate(hits, 1):
        head = " · ".join(x for x in (d["book"], d["title"]) if x)
        text = re.sub(r"Haftstrafe: (\d+)\b", r"Haftstrafe: \1 Hafteinheiten", d["text"])
        if d.get("links"):   # Verweise ergänzt das Programm selbst (zuverlässiger als die KI)
            text = re.sub(r"\s*\|?\s*Info:\s*[^|]*", "", text)
        parts.append(f"[{n}] {head}\n{text}")
    return "\n\n".join(parts)


def split_source(text: str) -> tuple[str, str]:
    """Trennt die Zeile 'Quelle: …' von der eigentlichen Antwort (auch während des Streamens)."""
    m = re.search(r"\n\s*Quelle:\s*(.*)$", text, flags=re.S)
    if m:
        src = re.sub(r"^(Quelle:\s*)+", "", m.group(1).strip()).strip()
        return text[: m.start()].strip(), src
    text = re.sub(r"\n\s*Q(u(e(l(l(e)?)?)?)?)?$", "", text)  # halbfertige Quellenzeile beim Streamen
    return text.strip(), ""


def learned_hints(examples, rejected) -> str:
    """Was das Programm aus früheren Bewertungen gelernt hat."""
    out = ""
    if examples:
        out += "So wurden ähnliche Fragen schon GUT beantwortet (Ton und Genauigkeit übernehmen):\n"
        out += "".join(f"- Frage: {q}\n  Antwort: {a}\n" for q, a in examples) + "\n"
    if rejected:
        out += ("Diese Antworten auf genau diese Frage wurden als SCHLECHT bewertet. Mach es anders und besser: "
                "prüfe die Auszüge nochmal genau, nenne die fehlenden oder falschen Punkte richtig und formuliere neu:\n")
        out += "".join(f"- {a}\n" for a in rejected) + "\n"
    return out


def _clean(text: str) -> str:
    text = re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S)   # falls ein Modell doch "denkt"
    # angehängte Floskeln wie "…, gibt's." / "…, geht's." / "…, klar." entfernen
    text = re.sub(r",\s*(?:gibt|geht)[’']s(?=[.!])|,\s*klar(?=[.!])", "", text)
    text = re.sub(r"^\s*Antwort:\s*", "", text)
    text = re.sub(r"^\s*(?:Okay|Ok|Also|Alles klar|Gut)[.,!:]?\s*\n+", "", text)          # Einleitungsfloskel
    # "Absatz 3 sagt, dass …" / "Absatz 3:" klingt abgelesen
    text = re.sub(r"(?m)^\s*(?:\*\*)?(?:Absatz|Abs\.)\s*\d+\w?\s*(?:(?:sagt|besagt|bedeutet|erklärt|regelt|meint|heißt|"
                  r"legt fest|bestimmt|beschreibt)\s*,?\s*(?:dass\s+)?)?[:.-]?(?:\*\*)?\s*[:.-]?\s*", "", text)
    text = re.sub(r"(?m)^(sagt|besagt|bedeutet|erklärt|regelt|meint|legt fest|bestimmt|beschreibt),?\s*(dass\s+)?", "", text)
    text = re.sub(r"(?m)^([a-zäöü])", lambda m: m.group(1).upper(), text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.lstrip()


def ask(question: str, hits: list[tuple[float, dict]], on_text, model: str, extra: dict | None = None,
        key: str | None = None, examples: list[tuple[str, str]] | None = None,
        rejected: list[str] | None = None, temperature: float | None = None,
        max_tokens: int | None = None) -> str:
    """
    Streamt die Antwort; on_text(bisheriger_text) wird bei jedem Stück aufgerufen.
    Gibt den fertigen Text zurück, "" wenn es keine Prüfungsfrage war.
    """
    payload = {
        "model": model,
        "stream": True,
        "keep_alive": KEEP_ALIVE,
        "options": {**BASE_OPTIONS, **(extra or {}), **({"temperature": temperature} if temperature else {}),
                    **({"num_predict": max_tokens} if max_tokens else {})},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Auszüge:\n{build_context(hits)}\n\n"
                                        + (f"KERNAUSSAGE (stimmt sicher): {key}\n\n" if key else "")
                                        + learned_hints(examples, rejected)
                                        + f"Frage: {question}\nAntwort:"
                                        + (" /no_think" if model.startswith("qwen3") else "")},
        ],
    }
    if model.startswith(("qwen3", "deepseek", "gpt-oss")):
        payload["think"] = False  # kein langes "Nachdenken" - wir brauchen Tempo
    raw = ""
    with requests.post(f"{OLLAMA_URL}/api/chat", json=payload, stream=True, timeout=(5, 120)) as r:
        if r.status_code >= 400:
            raise RuntimeError(r.text[:200])
        for line in r.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if data.get("error"):
                raise RuntimeError(data["error"])
            raw += data.get("message", {}).get("content", "")
            text = _clean(raw)
            if text.strip() not in ("", "-", "–"):
                on_text(text)
            if data.get("done"):
                break
    text = split_source(_clean(raw).strip())[0]
    if text in ("-", "–", ""):
        return ""
    return text + "\nQuelle: " + source_of(hits)


# ---------------------------------------------------------------- ganzer Paragraph: Absatz für Absatz
PARA_SYSTEM = """Du erklärst einen Paragraphen (Serverregeln vom GTA-RP-Server GVMP) für eine mündliche Prüfung. Der Spieler sagt deine Sätze nach. Es soll locker und in eigenen Worten klingen, aber inhaltlich genau stimmen.

Form:
0) Ein kurzer Satz, worum es in dem Paragraphen geht.
Dann für JEDEN Absatz genau eine Zeile mit derselben Nummer: "1) …", "2) …" usw. Keinen Absatz auslassen, keine zusammenlegen, nichts danach.

Inhalt:
- In jede Zeile nur den Inhalt von genau diesem Absatz.
- Jede Zahl gehört zu demselben Begriff wie im Text. Beispiel: "Kaution hinterlegt und mindestens 75 HE Haftstrafe" ist NICHT "Kaution von 75 HE".
- Bedingungen genau übernehmen: "und" bleibt "und", "oder" bleibt "oder", Verbote bleiben Verbote, Ausnahmen bleiben Ausnahmen. Wer etwas darf, muss oder entscheidet, bleibt gleich.
- Inhaltlich ganz nah am Text bleiben: dieselbe Aussage, nur einfacher und lockerer gesagt. Lieber ein Wort aus dem Text behalten als eins erfinden. Zeitpunkte genau lassen ("nach dem Urteil" bleibt "nach dem Urteil").
- Das Wichtige behalten: wer, was, Zahlen, Fristen, Bedingungen, Häufigkeiten ("mindestens zweimal"). Jede genannte Behörde und Person nennen, keine weglassen. Nichts dazuerfinden.
- Ränge mit Plus so sagen: "Rang 5+" = "ab Rang 5".
- Zahlen als Ziffern schreiben, genau wie im Text (7,5 Stunden, 5 Tage, 75 HE).
- Ämter und Behörden mit ihrem Namen lassen (Oberster Gerichtshof, Gouverneur, Justiz, Staatsanwaltschaft).
- Paragraphennummern weglassen, nur sagen, worum es geht (z. B. "Fallüberprüfung" statt "§ 26 StPO").

Ton:
- Einfache Wörter, kurze Sätze, wie gesprochen. "man" statt "du", kein Slang.
- Zeilen nicht mit "Absatz", "Der Paragraph" oder "Hier" anfangen. Verboten: besagt, regelt, legt fest, bestimmt, gemäß, grundsätzlich, sofern, jedoch, zudem, Exekutivbeamte (sag "Beamte")."""

PARA_EXAMPLE_Q = """Paragraph: § 7 Hausfriedensbruch (AGB)
1) Das Betreten oder Aufhalten auf einem Privatgrundstück, in einer Privatwohnung oder in privaten Geschäftsräumen ohne Genehmigung des Eigentümers ist verboten, außer, wenn das eigene Leib und Leben in Gefahr ist.
2) Ausnahmen gelten für Exekutivbeamte, wenn eine Ordnungswidrigkeit oder Straftat vorliegt, um größeren materiellen Schaden abzuwenden, bei dringendem Tatverdacht sowie bei einem richterlichen Durchsuchungsbeschluss.
3) Notfallhelfer dürfen, um das Leben Dritter zu retten oder um materiellen Schaden abzuwenden, Privatgrundstücke, Privatwohnungen oder private Geschäftsräume ohne Genehmigung des Eigentümers betreten. Um gewährleisten zu können, dass Notfallhelfer zu jeder Zeit Gebäude/Räume betreten können, ist ihnen erlaubt, sich mit einer Feueraxt Zutritt zu verschaffen."""

PARA_EXAMPLE_A = """0) Da geht's um Hausfriedensbruch.
1) Fremde Grundstücke, Wohnungen oder Geschäftsräume darf man ohne Erlaubnis vom Eigentümer nicht betreten, außer man ist selbst in Lebensgefahr.
2) Beamte dürfen trotzdem rein, wenn eine Ordnungswidrigkeit oder Straftat vorliegt, um größeren Sachschaden zu verhindern, bei dringendem Tatverdacht oder mit richterlichem Durchsuchungsbeschluss.
3) Notfallhelfer dürfen ohne Erlaubnis rein, um Leben zu retten oder Sachschaden zu verhindern, und dürfen sich dafür auch mit der Feueraxt Zugang verschaffen."""

_PARA_LINE = re.compile(r"(?m)^\s*(?:\*\*)?\(?(\d{1,2}\w?)\)(?:\*\*)?\s*")


# Gesetzeswörter, die das kleine Modell gern falsch versteht -> Bedeutung mitgeben, wenn sie vorkommen
GLOSSAR = [
    (r"erlass", "erlassen / Hafterlass = Haft streichen, jemandem Haft schenken (sag 'erlassen' oder 'streichen'). NICHT verhängen oder geben"),
    (r"insass", "Insasse = jemand, der schon im Gefängnis sitzt (sag 'Insasse' oder 'wer im Knast sitzt')"),
    (r"tatverdächtig", "Tatverdächtiger = jemand, der beschuldigt ist (noch nicht im Gefängnis)"),
    (r"beschuldigt", "Beschuldigter = Person, gegen die wegen einer Tat ermittelt wird"),
    (r"obliegt|obliegen", "X obliegt Y = Y ist für X zuständig"),
    (r"bedarf", "bedarf der Genehmigung = braucht eine Genehmigung"),
    (r"rechtsvertretung", "Rechtsvertretung = Anwalt"),
    (r"dritte", "Dritte = andere Leute, nicht die Beteiligten selbst"),
    (r"einlassung", "Einlassung = Aussage des Verdächtigen zu den Vorwürfen"),
    (r"entfällt|entfallen", "entfällt = gibt es nicht / fällt weg"),
    (r"verwirk", "verwirkt = man verliert das Recht"),
    (r"vollstreck", "vollstrecken = umsetzen, durchführen"),
    (r"gewährung|gewähr", "gewähren = erlauben, zugestehen"),
    (r"unverzüglich", "unverzüglich = sofort"),
    (r"rang\s*\d+\s*\+", "Rang 5+ = Rang 5 oder höher. Ränge immer mit Behörde und Zahl nennen"),
    (r"exekutiv", "Exekutivbeamte = Beamte der Exekutive (z. B. Polizei, FIB). Nicht mit Justizbeamten verwechseln"),
    (r"justizbeamt", "Justizbeamter = Beamter der Justiz. So lassen, nicht 'Richter' daraus machen"),
    (r"reduzier|verkürz|minder", "reduzieren / verkürzen / mindern = weniger machen"),
    (r"ausschließlich", "ausschließlich = nur"),
    (r"unzulässig", "unzulässig = nicht erlaubt"),
]
# (Wort im Gesetz, Wort in der Antwort, Hinweis): Antwort hat das Gegenteil geschrieben
GEGENTEIL = [
    (r"erlass", r"verhäng|aufbrumm|verurteil", "erlassen heißt Haft streichen, nicht verhängen"),
    (r"verboten|untersagt|nicht gestattet|unzulässig", r"\b(darf|dürfen|erlaubt)\b(?!.*\bnicht\b)", "es ist verboten"),
    (r"insass", r"tatverdächtig|verdächtig", "es geht um Insassen (sitzen schon im Gefängnis)"),
    (r"tatverdächtig", r"insass|häftling", "es geht um Tatverdächtige, nicht um Insassen"),
]


def glossar_for(text: str) -> str:
    low = text.lower()
    hints = [h for pat, h in GLOSSAR if re.search(pat, low)]
    return ("Wortbedeutungen:\n- " + "\n- ".join(hints) + "\n\n") if hints else ""


def _must_numbers(src: str) -> set[str]:
    """Zahlen, die in den Satz gehören (ohne Verweise wie 'Abs. 3, 4 und 7' oder '§ 26 StPO')."""
    t = re.sub(r"(?:§+|Abs\.|Absatz|Absätze|Art\.|Artikel|Nr\.)\s*\d+\w?(?:\s*(?:,|und|oder|-|bis)\s*\d+\w?)*", " ", src)
    t = re.sub(r"\b\d+\s*(?:StPO|StGB|StVO|BtMG|AGB|AgB|GG)\b", " ", t)
    return {n.replace(".", "") for n in re.findall(r"\d+(?:[.,]\d+)?", t)}


# (Wort im Gesetz, eins davon muss in der Antwort stehen, Hinweis)
PFLICHT = [
    (r"erlass", r"erlass|streich|schenk|nachlass|kürz|reduzier|weniger", "erlassen = Haft streichen, schreib 'erlassen' oder 'streichen'"),
    (r"insass", r"insass|gefängnis|knast|häftling|inhaftiert|sitzt|sitzen", "es geht um Insassen (wer schon im Gefängnis sitzt)"),
    (r"tatverdächtig", r"verdächtig|beschuldigt", "es geht um Tatverdächtige"),
    (r"verboten|untersagt", r"verboten|nicht|kein|untersagt", "es ist verboten"),
    (r"justizbeamt", r"justiz", "Justizbeamter (nicht Richter)"),
]
# Behörden/Ämter: was im Absatz steht, muss in den Satz (Kurzform zählt auch)
STELLEN = [
    (r"staatsanwalt", r"staatsanwalt|\bsta\b", "Staatsanwaltschaft"),
    (r"military police", r"military police|\bmp\b|militärpoliz", "Military Police"),
    (r"federal investigation|\bfib\b", r"federal investigation|\bfib\b|\bfbi\b", "FIB"),
    (r"international affairs|\biaa\b", r"international affairs|\biaa\b", "International Affairs Agency (IAA)"),
    (r"\blspd\b", r"\blspd\b", "LSPD"),
    (r"\barmy\b", r"\barmy\b|armee", "Army"),
    (r"generalstab", r"generalstab", "Generalstab"),
    (r"gouverneur", r"gouverneur", "Gouverneur"),
    (r"oberste[nr]? gerichtshof", r"oberste[nr]? gerichtshof", "Oberster Gerichtshof"),
    (r"justizminister", r"justizminister", "Justizminister"),
    (r"secret service", r"secret service", "Secret Service"),
]
ZAHLWORT = {"null": "0", "eins": "1", "ein": "1", "eine": "1", "zwei": "2", "zweimal": "2", "drei": "3", "dreimal": "3",
            "vier": "4", "fünf": "5", "sechs": "6", "sieben": "7", "acht": "8", "neun": "9", "zehn": "10",
            "elf": "11", "zwölf": "12", "zwanzig": "20", "dreißig": "30", "fünfzig": "50", "hundert": "100"}


EINFACH = [                       # Amtsdeutsch -> Alltagsdeutsch, ohne KI (Bedeutung bleibt sicher gleich)
    (r"\bRang\s*(\d+)\s*\+", r"ab Rang \1"),
    (r"\bHafteinheiten\b", "HE"),
    (r"\bgemä(?:ß|ss)\b|\bgem\.", "nach"),
    (r"\bbedarf der Genehmigung\b", "braucht die Genehmigung"),
    (r"\bbedarf\b", "braucht"),
    (r"\bDas Erlassen von\b", "Das Streichen (Erlassen) von"),
    (r"\bBei Hafterlass\b", "Beim Streichen von Haft (Hafterlass)"),
    (r"\bobliegt der\b", "ist Sache der"),
    (r"\bobliegt dem\b", "ist Sache des"),
    (r"\bSofern\b", "Wenn"), (r"\bsofern\b", "wenn"),
    (r"\bunverzüglich\b", "sofort"),
    (r"\bausschließlich\b", "nur"),
    (r"\bunzulässig\b", "nicht erlaubt"),
    (r"\bzulässig\b", "erlaubt"),
    (r"\bist verwirkt\b", "verfällt"),
    (r"\bExekutivbeamten\b", "Beamten"), (r"\bExekutivbeamte\b", "Beamte"),
    (r"\bRechtsvertretung\b", "Anwalt (Rechtsvertretung)"),
]


def simplify(text: str) -> str:
    for pat, rep in EINFACH:
        text = re.sub(pat, rep, text)
    text = re.sub(r"\s*\((?:OOC|ooc)[^)]*\)", "", text)      # OOC-Hinweise gehören nicht in die Antwort
    text = re.sub(r"\s*•\s*", "; ", text).strip("; ")
    return re.sub(r"\s{2,}", " ", text)


def rank_note(src: str, line: str = "") -> str:
    """'LSPD Rang 3+/FIB Rang 2+' -> '(LSPD ab Rang 3, FIB ab Rang 2)' - nur was im Satz noch fehlt."""
    pairs = [(w, n) for w, n in re.findall(r"\b([A-ZÄÖÜ][\wÄÖÜäöü-]*)\s+Rang\s*(\d+)\s*\+", src)
             if not re.search(rf"{re.escape(w[:5])}\w*\W+(?:\w+\W+){{0,3}}?(?:ab|mindestens)\s+rang\s*{n}\b", line, re.I)]
    return "(" + ", ".join(f"{w} ab Rang {n}" for w, n in pairs) + ")" if pairs else ""


def _patch(src: str, line: str, probs: list[str]) -> str:
    """Satz stimmt nach der Nachbesserung immer noch nicht: Fehlendes anhängen,
    oder - wenn etwas ins Gegenteil verdreht ist - die vereinfachte Fassung des Gesetzestexts nehmen."""
    sinn = {h for _, _, h in GEGENTEIL} | {h for _, _, h in PFLICHT}
    if not line or any(p in sinn for p in probs) or any(p.startswith("Satz fehlt") for p in probs):
        t = simplify(src)
        t = re.sub(r"\s*\((?:OOC|ooc)[^)]*\)", "", t)
        return t[0].upper() + t[1:] if t else line
    extra = []
    note = rank_note(src, line) if any("Rang" in p for p in probs) else ""
    if note:
        extra.append(note[1:-1])
    for p in probs:
        if p.startswith("diese Stellen fehlen: "):
            names = [n for n in p.split(": ", 1)[1].split(", ") if n.split()[0].lower() not in note.lower()]
            if names:
                extra.append("dazu auch: " + ", ".join(names))
        elif p.startswith("diese Zahlen müssen mit rein: ") and not any("Rang" in q for q in probs):
            return simplify(src)            # Zahl fehlt -> lieber der sichere Text
    return line.rstrip(".") + (" (" + "; ".join(extra) + ")." if extra else ".")


def check_line(src: str, line: str) -> list[str]:
    """Was an dieser Zeile nicht stimmt (leer = ok)."""
    if not line:
        return ["Satz fehlt"]
    probs = []
    have = {n.replace(".", "") for n in re.findall(r"\d+(?:[.,]\d+)?", line)}
    have |= {ZAHLWORT[w] for w in re.findall(r"[a-zäöüß]+", line.lower()) if w in ZAHLWORT}
    miss = sorted(n for n in _must_numbers(src) if n not in have)
    if miss:
        probs.append("diese Zahlen müssen mit rein: " + ", ".join(miss))
    ls, ll = src.lower(), line.lower()
    for r in re.findall(r"rang\s*(\d+)\s*\+", ls):
        if not re.search(rf"(?:ab|mindestens)\s+rang\s*{r}\b|rang\s*{r}\s*\+|rang\s*{r}\s+(?:oder|und)\s+(?:höher|mehr|drüber)", ll):
            probs.append(f"'Rang {r}+' heißt 'ab Rang {r}', das muss so drin sein")
            break
    for a, b, hint in PFLICHT:
        if re.search(a, ls) and not re.search(b, ll):
            probs.append(hint)
    miss = [name for a, b, name in STELLEN if re.search(a, ls) and not re.search(b, ll)]
    if miss:
        probs.append("diese Stellen fehlen: " + ", ".join(miss))
    for a, b, hint in GEGENTEIL:
        if re.search(a, ls) and re.search(b, ll) and not re.search(b, ls):
            probs.append(hint)
    return probs


def paragraph_parts(d: dict) -> list[tuple[str, str]]:
    """'Abs. 1: …\nAbs. 2: …' -> [('1', '…'), ('2', '…')] ohne entfallene Absätze."""
    out = []
    for line in d["text"].split("\n"):
        m = re.match(r"\s*(?:.*?\b)?Abs\.\s*(\d+\w?)\s*:\s*(.*)", line)
        if m and m.group(2).strip() and not re.fullmatch(r"\W*(entf(?:ä|ae)llt|entfallen)\W*", m.group(2).strip(), re.I):
            out.append((m.group(1), m.group(2).strip()))
    return out


def _para_lines(raw: str) -> dict[str, str]:
    raw = re.sub(r"<think>.*?(</think>|$)", "", raw, flags=re.S)
    out, cur = {}, None
    for line in raw.split("\n"):
        m = _PARA_LINE.match(line)
        if m:
            cur = m.group(1)
            out[cur] = line[m.end():].strip()
        elif cur and line.strip():
            out[cur] += " " + line.strip()
    return out


def _tidy(line: str) -> str:
    line = _clean(line).strip()
    line = re.sub(r"^(?:Das|Es|Hier|Da) geht(?:[’']s)? (?:hier |es )?um\b", "Da geht's um", line)
    return (line[0].upper() + line[1:]) if line else ""


def _fix_line(src: str, probs: list[str], model: str, extra: dict | None, prev: str) -> str:
    """Einen einzelnen Absatz neu formulieren, mit konkretem Hinweis, was fehlte."""
    payload = {
        "model": model, "stream": False, "keep_alive": KEEP_ALIVE,
        "options": {**BASE_OPTIONS, **(extra or {}), "num_predict": 140},
        "messages": [
            {"role": "system", "content": PARA_SYSTEM},
            {"role": "user", "content": glossar_for(src) + "Sag nur diesen einen Absatz in 1 bis 2 kurzen, lockeren Sätzen "
                                        "in eigenen Worten, ohne Nummer davor.\n"
                                        f"Absatz: {simplify(src)}\n\nDein erster Versuch war: {prev}\n"
                                        f"Das stimmte nicht: {'; '.join(probs)}.\nNeuer Satz:"},
        ],
    }
    if model.startswith(("qwen3", "deepseek", "gpt-oss")):
        payload["think"] = False
    r = requests.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=(5, 60))
    r.raise_for_status()
    return _tidy(_PARA_LINE.sub("", r.json().get("message", {}).get("content", "")).replace("\n", " "))


def _para_text(raw: str) -> str:
    """'0) …\n1) …' -> Zeilen ohne Nummern, für die Anzeige."""
    raw = re.sub(r"<think>.*?(</think>|$)", "", raw, flags=re.S)
    lines = []
    for line in _PARA_LINE.sub("", raw).split("\n"):
        line = _clean(line).strip()
        line = re.sub(r"^(?:Das|Es|Hier|Da) geht(?:[’']s)? (?:hier |es )?um\b", "Da geht's um", line)
        if line:
            lines.append(line[0].upper() + line[1:])
    return "\n".join(lines)


def ask_paragraph(doc: dict, on_text, model: str, extra: dict | None = None,
                  temperature: float | None = None) -> str:
    """Ganzer Paragraph: jeder Absatz genau ein eigener Satz (das kleine Modell vermischt sonst Zahlen/Bedingungen)."""
    parts = paragraph_parts(doc)
    book = re.search(r"\[(\w+)\]", doc.get("book", ""))
    head = f"Paragraph: {doc['title']}" + (f" ({book.group(1)})" if book else "")
    body = "\n".join(str(n) + ") " + simplify(t) for n, t in parts)
    payload = {
        "model": model, "stream": True, "keep_alive": KEEP_ALIVE,
        "options": {**BASE_OPTIONS, **(extra or {}), **({"temperature": temperature} if temperature else {}),
                    "num_predict": min(700, 60 + 75 * len(parts))},
        "messages": [
            {"role": "system", "content": PARA_SYSTEM},
            {"role": "user", "content": PARA_EXAMPLE_Q},
            {"role": "assistant", "content": PARA_EXAMPLE_A},
            {"role": "user", "content": glossar_for(body) + f"{head}\n{body}" + (" /no_think" if model.startswith("qwen3") else "")},
        ],
    }
    if model.startswith(("qwen3", "deepseek", "gpt-oss")):
        payload["think"] = False
    raw = ""
    with requests.post(f"{OLLAMA_URL}/api/chat", json=payload, stream=True, timeout=(5, 120)) as r:
        if r.status_code >= 400:
            raise RuntimeError(r.text[:200])
        for line in r.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if data.get("error"):
                raise RuntimeError(data["error"])
            raw += data.get("message", {}).get("content", "")
            text = _para_text(raw)
            if text:
                on_text(text)
            if data.get("done"):
                break
    # Gegenprüfung: jede Zeile gegen ihren Absatz (Zahlen/Ränge drin? nichts ins Gegenteil verdreht?)
    got = _para_lines(raw)
    lines = [_tidy(got.get("0", ""))] if got.get("0") else []
    fixed = 0
    for n, src in parts:
        line = _tidy(got.get(n, ""))
        probs = check_line(src, line)
        if probs and fixed < 6:
            fixed += 1
            try:                            # Nachbesserung zählt nur, wenn sie ganz stimmt
                new = _fix_line(src, probs, model, extra, line)
                if new and not check_line(src, new):
                    line, probs = new, []
            except Exception:
                pass
        if probs:
            line = _patch(src, line, probs)
        if line:
            lines.append(line)
    text = "\n".join(lines) or _para_text(raw)
    return (text + "\nQuelle: " + source_of([(1.0, doc)])) if text else ""


def source_of(hits: list[tuple[float, dict]]) -> str:
    """Quellenangabe aus der Gesetzesstelle, die die KI bekommen hat (nicht von der KI erfunden)."""
    if not hits:
        return ""
    d = hits[0][1]
    m = re.search(r"\[(\w+)\]", d["book"])
    book = m.group(1) if m else ("DA" if "Dienstanweisung" in d["book"] else d["book"])
    title = d["title"]
    if book and book not in title:
        title = f"{title} ({book})"
    return title
