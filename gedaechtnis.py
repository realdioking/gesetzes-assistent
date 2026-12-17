"""
Gedächtnis der KI: merkt sich gestellte Fragen und ihre Antworten und lernt daraus.

- 👍  Antwort ist gut  -> kommt beim nächsten Mal sofort (ohne KI, auch wenn die KI aus ist)
- 👎  Antwort ist schlecht -> KI versucht es sofort nochmal anders; die schlechte Antwort bekommt sie als
      Negativbeispiel, damit sie den Fehler nicht wiederholt
- Gute Antworten dienen der KI als Vorbild für ähnliche Fragen zum selben Gesetz.
- Wird eine Frage 3x gestellt und nie mit 👎 bewertet, gilt die Antwort automatisch als bewährt.
- Ändert sich das Gesetz (update_gesetze.bat), wird die gemerkte Antwort verworfen.

Gespeichert in %APPDATA%\\GesetzesAssistent\\gedaechtnis.json (nur lokal).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from law_index import paragraph_ref, word_tokens

FILE = Path(os.environ.get("APPDATA", str(Path.home()))) / "GesetzesAssistent" / "gedaechtnis.json"
AUTO_OK = 3          # so oft gestellt ohne 👎 -> gilt als bewährt
MAX_ENTRIES = 2000


def doc_key(hits) -> tuple[str, str]:
    """Welche Gesetzesstelle zur Frage gehört (+ Prüfsumme ihres Textes, um Gesetzesänderungen zu erkennen)."""
    if not hits:
        return "", ""
    d = hits[0][1]
    key = f"{d.get('book', '')}|{d.get('title', '')}"
    return key, hashlib.md5(d.get("text", "").encode("utf-8")).hexdigest()[:12]


# Allerweltswörter, die für den Sinn einer Prüfungsfrage nichts ausmachen
FILLER = {"mach", "mache", "macht", "tun", "tut", "durchfueh", "geht", "gehen", "kriegt", "krieg", "bekomm",
          "bekommt", "agent", "agente", "beamt", "beamte", "jeman", "eigen", "eigent", "genau", "nochm", "denn",
          "dauer", "dauert", "lang", "lange", "erkla", "erzae", "erzaeh", "wiss", "weiss", "kennst", "nenn"}


def q_words(question: str) -> set[str]:
    # Wortanfänge (5 Buchstaben) gleichen Endungen aus: "alleine"/"allein", "Hausdurchsuchung"/"-en"
    w = {t[:5] for t in word_tokens(question)} - FILLER
    # Zahlen (Paragraphen, Ränge) zählen mit - "§ 7" und "§ 8" sind verschiedene Fragen
    return w | set(re.findall(r"\d+", question))


def ref_of(question: str) -> list | None:
    r = paragraph_ref(question)
    return list(r) if r else None


def similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class Memory:
    def __init__(self, path: Path = FILE):
        self.path = path
        self.lock = threading.Lock()
        self.entries: list[dict] = []
        try:
            self.entries = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            self.entries = []
        self._next = max((e.get("id", 0) for e in self.entries), default=0) + 1

    # ---------------------------------------------------------------- Hilfen
    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.entries, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except Exception:
            pass

    @staticmethod
    def trusted(e: dict) -> bool:
        """Bewährte Antwort: mit 👍 bestätigt oder oft gestellt und nie abgelehnt."""
        if e.get("bad", 0) > e.get("good", 0):
            return False
        return e.get("good", 0) > 0 or (e.get("asked", 0) >= AUTO_OK and e.get("bad", 0) == 0)

    def get(self, entry_id: int) -> dict | None:
        return next((e for e in self.entries if e["id"] == entry_id), None)

    # ---------------------------------------------------------------- Suchen
    def find(self, question: str, hits) -> dict | None:
        """Gleiche (oder sehr ähnliche) Frage zur selben Gesetzesstelle."""
        key, h = doc_key(hits)
        w, ref = q_words(question), ref_of(question)
        best, best_s = None, 0.0
        with self.lock:
            for e in self.entries:
                if e.get("v", 1) < 3 and (e.get("ref") or "\n" in e.get("answer", "")):
                    continue                 # Paragraphen-Antwort aus alter Version (Absätze vermischt)
                same_doc = e["doc"] == key
                if ref or e.get("ref"):
                    # Paragraphen-Frage: nur genau derselbe Paragraph (+ Absatz + Gesetz) zählt
                    s = 1.0 if (ref == e.get("ref") and same_doc) else 0.0
                else:
                    s = similarity(w, set(e["words"]))
                if not (s >= 0.85 or (same_doc and s >= 0.6)):
                    continue
                if same_doc and e["hash"] != h:
                    continue                 # Gesetz hat sich geändert -> alte Antwort gilt nicht mehr
                if s > best_s:
                    best, best_s = e, s
        return best

    def examples(self, hits, exclude: dict | None = None, n: int = 2) -> list[tuple[str, str]]:
        """Bewährte Antworten auf andere Fragen zu denselben Gesetzesstellen – als Vorbild für die KI."""
        keys = {f"{d.get('book', '')}|{d.get('title', '')}" for _, d in hits[:3]}
        with self.lock:
            good = [e for e in self.entries if e["doc"] in keys and e is not exclude and self.trusted(e)
                    and e.get("good", 0) > 0]
        good.sort(key=lambda e: (e["doc"] != doc_key(hits)[0], -e.get("good", 0)))
        return [(e["q"], e["answer"]) for e in good[:n]]

    # ---------------------------------------------------------------- Lernen
    def asked_again(self, e: dict):
        with self.lock:
            e["asked"] = e.get("asked", 0) + 1
            e["ts"] = time.time()
            self._save()

    def record(self, question: str, hits, answer: str, entry: dict | None = None, retry: bool = False) -> dict:
        """Neue KI-Antwort merken (oder die alte, schlechtere ersetzen). retry = Neuversuch nach 👎."""
        key, h = doc_key(hits)
        with self.lock:
            if entry is None:
                entry = {"id": self._next, "q": question, "words": sorted(q_words(question)),
                         "ref": ref_of(question), "doc": key, "v": 3,
                         "hash": h, "answer": answer, "good": 0, "bad": 0, "asked": 1, "rejected": [],
                         "ts": time.time()}
                self._next += 1
                self.entries.append(entry)
                if len(self.entries) > MAX_ENTRIES:   # älteste unbewertete zuerst raus
                    self.entries.sort(key=lambda e: (e.get("good", 0) > 0, e["ts"]))
                    del self.entries[0]
            else:
                if retry:
                    entry["asked"] = 1                 # neue Antwort nach 👎 muss sich erst wieder bewähren
                    entry["bad"] = 0
                else:
                    entry["asked"] = entry.get("asked", 0) + 1
                if answer != entry["answer"]:
                    entry["answer"], entry["v"] = answer, 3
                    entry["good"] = 0                  # neue Antwort muss sich erst bewähren
                entry["doc"], entry["hash"], entry["ts"] = key, h, time.time()
            self._save()
        return entry

    def rate(self, entry_id: int, good: bool) -> dict | None:
        with self.lock:
            e = self.get(entry_id)
            if e is None:
                return None
            if good:
                e["good"] = e.get("good", 0) + 1
                e["bad"] = 0
            else:
                e["bad"] = e.get("bad", 0) + 1
                e["good"] = 0
                if e["answer"] not in e["rejected"]:
                    e["rejected"] = (e["rejected"] + [e["answer"]])[-3:]
            self._save()
            return e

    @staticmethod
    def same(a: str, b: str) -> bool:
        n = lambda t: re.sub(r"\W+", " ", t.lower()).strip()
        return n(a) == n(b)

    def stats(self) -> tuple[int, int]:
        with self.lock:
            return len(self.entries), sum(1 for e in self.entries if self.trusted(e))
