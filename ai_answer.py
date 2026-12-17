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
    text = re.sub(r"(?m)^\s*(?:\*\*)?(?:Absatz|Abs\.)\s*\d+\w?\s*[:.-]?(?:\*\*)?\s*[:.-]?\s*", "", text)  # "Absatz 3:" klingt abgelesen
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
