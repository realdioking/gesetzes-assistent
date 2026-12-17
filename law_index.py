"""
Schnelle Volltextsuche über laws.json (BM25 auf Wortstämmen + Zeichen-n-Grammen,
damit auch deutsche Komposita wie "Geschwindigkeitsüberschreitung" gefunden werden).
Keine externen Abhängigkeiten, Suche dauert nur Millisekunden.

Test:  python law_index.py "wie viel kostet fahren ohne führerschein"
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

LAWS = Path(__file__).with_name("laws.json")

STOP = set("""
aber alle allem allen aller alles als also am an ander andere anderem anderen anderer anderes auch auf aus bei bin bis
bist da damit dann das dass dein deine dem den denn der des dich die dies diese diesem diesen dieser dieses dir doch dort
du durch ein eine einem einen einer eines er es euer eure für hab habe haben hat hatte hier hin ich ihm ihn ihnen ihr
im in ist ja jede jedem jeden jeder jedes jetzt kann kannst kein keine können man mein meine mich mir mit muss musst
nach nicht nichts noch nun nur ob oder ohne sehr sein seine sich sie sind so soll sollte sonst um und uns unser unter
viel vom von vor war waren was weil welche welchem welchen welcher welches wenn wer werde werden wie wieviel wird wir
wo womit worden würde zu zum zur über okay also genau mal bitte sag sage nenn nenne erkläre erklär frage gut ähm äh
strafe strafen bestraft passiert gibt gilt jemand person
""".split())

# Kleine Synonymliste für typische RP-/Gesetzesfragen (beliebig erweiterbar)
SYNONYMS = {
    "strafe": ["bußgeld", "geldstrafe", "haft", "hafteinheiten", "freiheitsstrafe"],
    "kostet": ["bußgeld", "geldstrafe", "strafe"],
    "knast": ["haft", "gefängnis", "freiheitsstrafe"],
    "gefängnis": ["haft", "freiheitsstrafe"],
    "auto": ["fahrzeug", "kraftfahrzeug", "kfz"],
    "fahrzeug": ["kfz", "kraftfahrzeug"],
    "führerschein": ["fahrerlaubnis", "lizenz", "kraftfahrzeug"],
    "waffe": ["waffen", "schusswaffe", "waffenschein", "waffenlizenz"],
    "drogen": ["betäubungsmittel", "btm"],
    "töten": ["mord", "totschlag", "tötung"],
    "schnell": ["geschwindigkeit", "geschwindigkeitsüberschreitung"],
    "rasen": ["geschwindigkeit", "geschwindigkeitsüberschreitung"],
    "festnahme": ["festnehmen", "verhaftung", "gewahrsam"],
    "durchsuchen": ["durchsuchung", "filzen"],
    "beamte": ["beamter", "polizist", "officer", "staatsbeamter"],
    "polizist": ["beamter", "officer", "lspd"],
    "beamtenbeleidigung": ["beleidigung", "beamte"],
    "he": ["hafteinheiten"],
    "hd": ["hausdurchsuchung"],
    "durchsuchung": ["hausdurchsuchung", "personenkontrolle"],
    "orten": ["ortung", "geortet"],
    "ortung": ["geortet", "orten"],
    "geordnet": ["geortet", "ortung", "orten"],   # typischer Hörfehler der Spracherkennung
    "geortnet": ["geortet", "ortung"],
    "aufo": ["ausbildung"],
    "rechte": ["miranda", "belehrung"],
}


def norm(text: str) -> str:
    text = text.lower()
    return (text.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss"))


def stem(w: str) -> str:
    # sehr leichter deutscher Stemmer (reicht für die Suche)
    for suf in ("ungen", "ung", "heiten", "keiten", "heit", "keit", "lich", "isch", "ern", "en", "er", "es", "em", "e", "n", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def words(text: str) -> list[str]:
    raw = re.findall(r"[a-zäöüß]+|\d+[a-z]?", text.lower())
    # Einzelbuchstaben bleiben drin (z.B. "Sicherheitsfreigabe B", "Flugschein A")
    return [w for w in raw if w not in STOP]


def word_tokens(text: str) -> list[str]:
    return [stem(norm(w)) for w in words(text)]


def gram_tokens(text: str, n: int = 4) -> list[str]:
    out = []
    for w in words(text):
        w = norm(w)
        if len(w) < n + 1:
            continue
        p = f"_{w}_"
        out += [p[i: i + n] for i in range(len(p) - n + 1)]
    return out


class BM25:
    def __init__(self, docs: list[list[str]], k1=1.4, b=0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]
        self.avg = (sum(self.len) / len(docs)) if docs else 1
        df = Counter()
        for d in self.tf:
            df.update(d.keys())
        N = len(docs)
        self.idf = {t: math.log(1 + (N - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        # invertierter Index für Geschwindigkeit
        self.post = {}
        for i, d in enumerate(self.tf):
            for t in d:
                self.post.setdefault(t, []).append(i)

    def scores(self, q: list[str]) -> dict[int, float]:
        s = {}
        for t in set(q):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i in self.post[t]:
                f = self.tf[i][t]
                denom = f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg)
                s[i] = s.get(i, 0.0) + idf * f * (self.k1 + 1) / denom
        return s


# ---------------------------------------------------------------------- Paragraphen-Nennung ("Paragraph 7 StPO")
NUM_WORDS = {w: i for i, w in enumerate(
    "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn "
    "siebzehn achtzehn neunzehn zwanzig einundzwanzig zweiundzwanzig dreiundzwanzig vierundzwanzig "
    "fünfundzwanzig sechsundzwanzig siebenundzwanzig achtundzwanzig neunundzwanzig dreißig".split())}
NUM_WORDS["ein"] = NUM_WORDS["eins"]
# gesprochene Gesetzesnamen -> Teil des Buchnamens in laws.json
LAW_NAMES = [   # Reihenfolge zählt: "§ 8 der AgB im StGB" -> AgB
    (r"agb|a\.?\s?g\.?\s?b\.?|allgemeinen? gesetzlichen? bestimmungen?|allgemeinen? bestimmungen?", "[AgB]"),
    (r"stpo|strafprozess\w*|stpo", "[StPO]"),
    # BtMG hat kein eigenes Buch: die Taten stehen im Strafkatalog als "§ 1 Abs. 5 BtMG"
    (r"btmg|b\.?\s?t\.?\s?m\.?\s?g\.?|bt\s?mg|betäubungsmittel\w*|betaeubungsmittel\w*", "StK:BtMG"),
    (r"stgb|stk|strafgesetz\w*|strafkatalog", "[StGB]"),
    (r"stvo|stvu|straßenverkehr\w*|strassenverkehr\w*|verkehrsordnung", "[StVO]"),
    (r"gg|grundgesetz", "[GG]"),
    (r"bdg|beamtendienst\w*|beamtengesetz", "[BDG]"),
    (r"luftvo|luftverkehr\w*|flughafen\w*", "[LuftVO]"),
    (r"zr|zivilrecht", "[ZR]"),
    (r"arbschg|arbeitsschutz\w*", "[ArbSchG]"),
    (r"gest|gewerbe\w*|steuerrecht", "[GeSt]"),
    (r"jfg|jagd\w*|fischerei\w*", "[JFG]"),
    (r"da|dienstanweisung|dienstvorschrift|fib-dienstanweisung", "FIB Dienstanweisung"),
    (r"patent\w*", "Patentrecht"),
]
_NUM = r"(\d{1,3}[a-z]?|" + "|".join(sorted(NUM_WORDS, key=len, reverse=True)) + r")"
PARA_RE = re.compile(r"(?:§+|paragra(?:ph|f)\w*|para|artikel|art\.?)\s*" + _NUM +
                     r"(?:\s*(?:,|\.)?\s*(?:absatz|abs\.?|punkt|nummer|nr\.?)\s*" + _NUM + r")?", re.I)


def _num(x: str | None) -> str | None:
    if x is None:
        return None
    x = x.lower()
    return str(NUM_WORDS[x]) if x in NUM_WORDS else x


def paragraph_ref(query: str) -> tuple[str, str | None, str | None] | None:
    """Erkennt 'Paragraph 7 StPO', '§ 26 Absatz 2', 'Artikel drei Grundgesetz' -> (nummer, absatz, buch-teil)."""
    m = PARA_RE.search(query)
    if not m:
        return None
    rest = query[m.end(): m.end() + 60].lower() + " " + query[: m.start()].lower()
    found = [part for pat, part in LAW_NAMES if re.search(rf"\b(?:{pat})\b", rest)]
    book = found[0] if found else None
    # "§ 3 Abs. 4 StVO Strafkatalog": die StVO-Zeile im Strafkatalog, nicht das StGB
    if book == "[StGB]" and not re.search(r"\b(?:stgb|strafgesetz\w*)\b", rest):
        other = [f for f in found if f in ("[StVO]", "[JFG]", "[GeSt]")]
        if other:
            book = "StK:" + other[0].strip("[]")
    absatz = m.group(2)
    if absatz is None:   # "§ 1 StVO Absatz 3" - Absatz nach dem Gesetzesnamen
        m2 = re.search(r"(?:absatz|abs\.?)\s*" + _NUM, query[m.end(): m.end() + 40], re.I)
        absatz = m2.group(1) if m2 else None
    return _num(m.group(1)), _num(absatz), book


def is_void(text: str) -> bool:
    return bool(re.fullmatch(r"\W*(entfallen|entfällt|entfaellt|weggefallen|aufgehoben|gestrichen)\W*", text.strip(), re.I))


def is_void_doc(d: dict) -> bool:
    return is_void(d["text"]) or bool(re.search(r"–\s*ENTF(?:Ä|AE)LLT\s*$|^§\s*\d+\w?\s+ENTF(?:Ä|AE)LLT", d["title"], re.I))


ABBR_END = re.compile(r"(?:\b[A-ZÄÖÜ]\.[A-ZÄÖÜ]|\b(?:Abs|Nr|Art|bzw|ggf|vgl|ca|inkl|evtl|max|min|mind|gem|Std|Min|Sek|St|Ziff|lit|"
                      r"z\.B|u\.a|d\.h|i\.V\.m|o\.ä|usw|etc)|\b\d{1,2})\.$")


def sentences(text: str) -> list[str]:
    """Teilt in Sätze, ohne bei 'Abs.', 'Nr.', 'z.B.' oder Aufzählungen ('1.') zu trennen."""
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ§0-9•(])", text)
    out = []
    for p in parts:
        if out and ABBR_END.search(out[-1]):
            out[-1] += " " + p
        else:
            out.append(p)
    return [x.strip() for x in out if len(x.strip()) > 8]


LABEL_RE = re.compile(r"^((?:Abs\.\s*\d+\w?|\d+\.\d+\w?|[^:]{1,60}Abs\.\s*\d+[^:]*)):\s*")


def paragraph_summary(d: dict, per_part: int = 230) -> str:
    """Ganzer Paragraph als Sofort-Antwort: JEDER Absatz mit seinem Kern (kurze Absätze ganz)."""
    lines = [l for l in d["text"].split("\n") if l.strip() and l.strip() != "…"]
    if len(lines) == 1:
        first = sentences(LABEL_RE.sub("", lines[0]))
        return f"{d['title']}: " + (first[0] if first else lines[0][:per_part])
    out = []
    for l in lines:
        m = LABEL_RE.match(l)
        label = m.group(1) if m else ""
        body = LABEL_RE.sub("", l).strip()
        if is_void(body):
            continue
        if len(body) > per_part:
            sents = sentences(body)
            body = sents[0] if sents else body[:per_part]
            if len(body) > per_part:
                body = body[:per_part].rsplit(" ", 1)[0] + " …"
            else:
                body += " …"
        label = re.sub(r"^.*?(Abs\.\s*\d+\w?)$", r"\1", label)   # "§ 10 Abs. 2" -> "Abs. 2"
        out.append(f"• {label + ': ' if label else ''}{body}")
    return f"{d['title']}:\n" + "\n".join(out)


# ---------------------------------------------------------------------------- "Enthält bereits …" auflösen
CODES = ("StGB", "StVO", "BtMG", "LuftVO", "JFG", "GeSt")
# Arten von Verweisen in der Info-Spalte des Strafkatalogs
LINK_INCL = re.compile(r"bereits|beinhaltet|enthält|enthaelt", re.I)        # Tat ist schon mit drin
LINK_EXCL = re.compile(r"nicht in verbindung|nicht zusammen|nicht kombinier", re.I)   # nicht zusätzlich vergeben
LINK_ANY = re.compile(r"Info:\s*[^|]*(?:bereits|beinhaltet|enthält|nicht in verbindung|nicht zusammen)[^|]*", re.I)
MAX_INCLUDES = 3      # so viele enthaltene Taten werden mit Namen genannt, der Rest nur gezählt


def wants_includes(query: str) -> bool:
    return bool(re.search(r"beinhalt|bein haltet|bin haltet|enthält|enthalt|umfasst|inklusive|mit drin|schon drin|bereits drin",
                          query.lower()))


def _pairs_text(pairs) -> str:
    shown = [f"{n} ({r})" if n else r for n, r in pairs[:MAX_INCLUDES]]
    text = ", ".join(shown[:-1]) + (" und " if len(shown) > 1 else "") + shown[-1]
    rest = pairs[MAX_INCLUDES:]
    if rest:
        text = ", ".join(shown) + (" und noch eine weitere" if len(rest) == 1 else f" und noch {len(rest)} weitere") + \
               (f" ({', '.join(r for _, r in rest)})" if len(rest) <= 5 else "")
    return text


def includes_sentence(d: dict) -> str:
    """'Mit drin sind schon: Körperverletzung (§ 3 Abs. 11 StGB), …' / 'Wird nicht zusammen vergeben mit: …'
    – ohne KI, immer korrekt."""
    out = []
    inc, exc = d.get("enthaelt_paare") or [], d.get("nicht_mit_paare") or []
    if inc:
        out.append(f"Mit drin {'ist' if len(inc) == 1 else 'sind'} schon: {_pairs_text(inc)}.")
    if exc:
        out.append(f"Wird nicht zusammen vergeben mit: {_pairs_text(exc)}.")
    return " ".join(out)



def link_suffix(d: dict) -> str:
    out = ""
    if d.get("enthaelt"):
        out += f" | Enthält bereits: {d['enthaelt']}"
    if d.get("nicht_mit"):
        out += f" | Nicht zusammen mit: {d['nicht_mit']}"
    return out


def _nums(text: str) -> list[int]:
    out = []
    for a, b in re.findall(r"(\d+)(?:\s*-\s*(\d+))?", text):
        a = int(a)
        out += list(range(a, int(b) + 1)) if b and int(b) >= a else [a]
    return out


def parse_includes(info: str, own_code: str = "StGB") -> list[tuple[str, int, int | None]]:
    """'§ 1 Abs. 25, 26, § 2 - 4 StGB, § 1 BtMG' -> [(StGB,1,25),(StGB,1,26),(StGB,2,None),…,(BtMG,1,None)]"""
    t = re.sub(r"^[^§]*", "", info)
    t = t.replace("–", "-").replace("&", ",").replace(";", ",").replace("/", ",")
    t = re.sub(r"(\d)(StGB|StVO|BtMG|LuftVO|JFG|GeSt)", r"\1 \2", t)
    items, pending = [], []
    for clause in re.split(r"(?=§)", t):
        m = re.match(r"§\s*(\d+)(?:\s*-\s*(\d+))?", clause)
        if not m:
            continue
        code = next((c for c in CODES if re.search(rf"\b{c}\b", clause)), None)
        rest = clause[m.end():]
        if re.search(r"Abs", rest):
            body = re.split(r"\b(?:StGB|StVO|BtMG|LuftVO|JFG|GeSt|StK)\b", rest.split("Abs", 1)[1])[0]
            new = [[None, int(m.group(1)), a] for a in _nums(body)]
        else:
            last = int(m.group(2) or m.group(1))
            new = [[None, p, None] for p in range(int(m.group(1)), last + 1)]
        pending += new
        if code:
            for it in pending:
                it[0] = code
            items += pending
            pending = []
    for it in pending:
        it[0] = own_code
    items += pending
    seen, out = set(), []
    for it in items:
        k = tuple(it)
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


class LawIndex:
    def __init__(self, path: Path = LAWS):
        if not path.exists():
            raise FileNotFoundError(f"{path} fehlt - zuerst scrape_laws.py ausführen.")
        alld = json.loads(path.read_text(encoding="utf-8"))
        self.docs = [d for d in alld if not is_void_doc(d)]
        self.void = [d for d in alld if is_void_doc(d)]          # entfallene Paragraphen/Absätze
        self._build_vocab()
        self._build_titles()
        full = [f"{d['book']} {d['title']} {d['text']}" for d in self.docs]
        heads = [f"{d['book']} {d['title']}" for d in self.docs]
        self.w = BM25([word_tokens(t) for t in full])           # Wörter im ganzen Abschnitt
        self.g = BM25([gram_tokens(t) for t in full])           # Wortteile (Komposita)
        self.t = BM25([word_tokens(t) + gram_tokens(t) for t in heads])  # nur Überschriften
        self._resolve_includes()

    def _resolve_includes(self):
        """Strafkatalog: 'Enthält bereits § 2 Abs. 3 StGB' -> mit dem Namen der Tat ergänzen (Feld 'enthaelt')."""
        rows, chapters = {}, {}
        for d in self.docs:
            m = re.match(r"§\s*(\d+)\s+Abs\.\s*(\d+)\s+(StGB|StVO|BtMG|LuftVO|JFG|GeSt)\s+–\s+(.+)", d["title"])
            if m and " | " in d["text"]:
                p, a, code, name = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4).strip()
                rows[(code, p, a)] = name
                topic = re.match(r"§\s*\d+\s+\w+\s+-\s+([^.]+)", d["text"])
                if topic:
                    chapters.setdefault((code, p), topic.group(1).strip())
        for d in self.docs:
            info = re.search(r"Info:\s*([^|]*)", d["text"])
            if not info or "§" not in info.group(1):
                continue
            kind = "excl" if LINK_EXCL.search(info.group(1)) else "incl" if LINK_INCL.search(info.group(1)) else None
            if not kind:
                continue
            own = re.search(r"\b(StGB|StVO|BtMG|LuftVO|JFG|GeSt)\b", d["title"])
            items = parse_includes(info.group(1), own.group(1) if own else "StGB")
            named, pairs = [], []
            for code, p, a in items:
                if a is None:
                    topic = chapters.get((code, p), "ganzes Kapitel")
                    named.append(f"§ {p} {code} ({topic}, alle Taten)")
                    pairs.append((f"alle Taten zum Thema {topic}", f"§ {p} {code}"))
                else:
                    name = rows.get((code, p, a))
                    named.append(f"§ {p} Abs. {a} {code}" + (f" ({name})" if name else ""))
                    pairs.append((name or "", f"§ {p} Abs. {a} {code}"))
            if not named:
                continue
            d["links"] = True
            text = ", ".join(named[:MAX_INCLUDES])
            rest = named[MAX_INCLUDES:]
            if rest:
                refs = [re.sub(r"\s*\(.*\)$", "", x) for x in rest]
                text += (" und eine weitere" if len(rest) == 1 else f" und {len(rest)} weitere") + (f" ({', '.join(refs)})" if len(rest) <= 5 else "")
            if kind == "excl":
                d["nicht_mit_paare"], d["nicht_mit"] = pairs, text
            else:
                d["enthaelt_paare"], d["enthaelt"], d["enthaelt_alle"] = pairs, text, named

    def synonyms(self, query: str) -> str:
        extra = []
        for w in words(query):
            extra += SYNONYMS.get(w, [])
        return " ".join(extra)

    def expand(self, query: str) -> str:
        return query + " " + self.synonyms(query)

    @staticmethod
    def _norm(d: dict) -> dict:
        m = max(d.values(), default=0) or 1
        return {i: v / m for i, v in d.items()}

    def _scores(self, bm: BM25, toks, syn_toks, syn_weight=0.3) -> dict:
        s = bm.scores(toks)
        for i, v in bm.scores(syn_toks).items():
            s[i] = s.get(i, 0) + syn_weight * v   # Synonyme zählen schwächer als die echten Wörter
        return self._norm(s)

    # ------------------------------------------------------------------ Hörfehler korrigieren
    def _build_vocab(self):
        known, vocab = set(), {}
        for d in self.docs + self.void:
            known.update(w.lower() for w in re.findall(r"[^\W\d_]+", d["title"] + " " + d["text"]))
            m = (re.match(r"§\s*\d+\s+Abs\.\s*\d+\s+\w+\s+–\s+(.+)", d["title"])       # Strafkatalog-Tat
                 or re.match(r"(?:§+|Art\.?)\s*\d+\w?\s+([^–(:]+)", d["title"]))
            if m:
                for w in re.findall(r"[^\W\d_]{6,}", m.group(1)):
                    vocab.setdefault(w.lower(), w)
        for w in ("Durchsuchungsbeschluss", "Hausdurchsuchung", "Hafteinheiten", "Beamtenbeleidigung", "Haftbefehl",
                  "Dienstanweisung", "Strafkatalog", "Sicherheitsfreigabe", "Beschlagnahmung", "Geldstrafe"):
            vocab.setdefault(w.lower(), w)
        self._known, self._vocab = known, vocab
        live = set()
        for d in self.docs:
            live.update(w.lower() for w in re.findall(r"[^\W\d_]+", d["title"] + " " + d["text"]))
        # entfallene Paragraphen, deren Name sonst nirgends vorkommt ("§ 39 Nebenklage")
        self._void_names = []
        for d in self.void:
            m = re.match(r"(§+|Art\.?)\s*(\d+\w?)\s+([^–(:]+)$", d["title"].strip())
            if not m or re.search(r"entf", m.group(3), re.I):
                continue
            words = [w.lower() for w in re.findall(r"[^\W\d_]{6,}", m.group(3))]
            if words and not any(w in live for w in words):
                self._void_names.append((words, d))
        self._vlist = list(vocab)

    def _close(self, word: str, cutoff: float):
        import difflib
        m = difflib.get_close_matches(word, self._vlist, 1, cutoff)
        return self._vocab[m[0]] if m else None

    def correct(self, text: str) -> str:
        """'Beweiführung' -> 'Beweisführung', 'Untersuchung Haft' -> 'Untersuchungshaft',
        'Durchsurance Beschluss' -> 'Durchsuchungsbeschluss'. Nur Wörter aus den Gesetzestiteln."""
        if not text or not hasattr(self, "_vocab"):
            return text
        parts = re.split(r"([^\W\d_]+)", text)          # ungerade Indizes = Wörter
        words = list(range(1, len(parts), 2))
        out, i = [], 0
        while i < len(words):
            done = False
            for n in (3, 2):                                # erst zusammengeschriebene Wörter versuchen
                if i + n > len(words):
                    continue
                idxs = words[i: i + n]
                if any(not re.fullmatch(r"[\s,\-]*", parts[k + 1]) for k in idxs[:-1]):
                    continue                                # nur über Leerzeichen/Komma/Bindestrich verbinden
                joined = "".join(parts[k] for k in idxs).lower()
                if len(joined) < 9:
                    continue
                cut = 0.86 if len(joined) < 15 else 0.78
                hit = self._close(joined, cut)
                if hit:
                    import difflib
                    r_all = difflib.SequenceMatcher(None, joined, hit.lower()).ratio()
                    for sub in (idxs[1:], idxs[:-1]):      # erstes/letztes Wort gehört nicht dazu
                        rest = "".join(parts[k] for k in sub).lower()
                        if difflib.SequenceMatcher(None, rest, hit.lower()).ratio() >= r_all:
                            hit = None
                            break
                if hit:
                    out.append((idxs, hit))
                    i += n
                    done = True
                    break
            if done:
                continue
            k = words[i]
            w = parts[k]
            if len(w) >= 5 and w.lower() not in self._known:
                hit = self._close(w.lower(), 0.8)
                lw = w.lower()
                if hit and abs(len(hit) - len(lw)) <= 2 and hit.lower()[: len(lw) - 2] == lw[: len(lw) - 2]:
                    hit = None                              # nur andere Endung ("schwerem"/"Schwere"): lassen
                if hit:
                    out.append(([k], hit))
            i += 1
        for idxs, hit in out:
            parts[idxs[0]] = hit
            for k in idxs[1:]:
                parts[k] = ""
                parts[k - 1] = ""                           # Trenner davor entfernen
        text = "".join(parts)
        # "Paragraph für" = "Paragraph vier"
        text = re.sub(r"\b(Paragra(?:ph|f)|§)\s+für\b", r"\1 4", text, flags=re.I)
        return re.sub(r"\s{2,}", " ", text).strip()

    # ------------------------------------------------------------------ Paragraph am Titel erkennen
    def _build_titles(self):
        t = {}
        for d in self.docs:
            if d["book"].startswith("Strafkatalog"):
                continue
            m = re.match(r"(§+|Art\.?)\s*(\d+\w?)\s+([^–(:]+)", d["title"])
            code = re.search(r"\[(\w+)\]", d["book"])
            if m and code:
                words = [w.lower() for w in re.findall(r"[^\W\d_]{4,}", m.group(3)) if w.lower() not in ("gg",)]
                if words and sum(map(len, words)) >= 8:
                    t.setdefault((code.group(1), m.group(2)), words)
        self._titles = t

    def title_ref(self, query: str):
        """'Definiere Paragraph A, Globale Durchsuchungsbeschlüsse, StPO' -> ('11', '[StPO]') über den Titel."""
        import difflib
        if not hasattr(self, "_titles"):
            return None
        qw = [w.lower() for w in re.findall(r"[^\W\d_]+", query)]
        qj = [qw[i] + qw[i + 1] for i in range(len(qw) - 1)]
        cand = qw + qj
        best = None
        for (code, num), words in self._titles.items():
            ok = all(difflib.get_close_matches(w, cand, 1, 0.8) for w in words)
            if ok and (best is None or sum(map(len, words)) > best[0]):
                best = (sum(map(len, words)), num, code)
        return (best[1], f"[{best[2]}]") if best else None

    def void_by_name(self, query: str):
        import difflib
        qw = [w.lower() for w in re.findall(r"[^\W\d_]+", query)]
        for words, d in getattr(self, "_void_names", []):
            if all(difflib.get_close_matches(w, qw, 1, 0.85) for w in words):
                code = re.search(r"\[(\w+)\]", d["book"])
                name = d["title"].strip() + (f" {code.group(1)}" if code else "")
                return {"book": d["book"], "title": name, "text": f"{name} ist entfallen, das gilt nicht mehr.",
                        "void": True, "_ref": True, "source": d.get("source", "")}
        return None

    def search(self, query: str, k: int = 3) -> list[tuple[float, dict]]:
        gone = None if PARA_RE.search(query) else self.void_by_name(query)
        if gone:
            return [(2.0, gone)] + self._search(query, k)[: k - 1]
        if not wants_includes(query) or PARA_RE.search(query):
            return self._name_boost(query, self._search(query, max(k, 8)))[:k]
        # "Was ist in Mord alles enthalten?": die Frage-Wörter nicht mitsuchen, Strafkatalog-Taten bevorzugen
        core = re.sub(r"\b(?:\w*beinhalt\w*|bein haltet|bin haltet|\w*enth(?:ä|a)lt\w*|umfass\w*|inklusive|alles|mit drin|schon drin|"
                      r"bereits drin|drin|bereits|schon)\b", " ", query, flags=re.I)
        hits = self._name_boost(core, self._search(core, max(k, 12)))
        if hits:
            top = hits[0][0]
            hits.sort(key=lambda h: -(h[0] * (1.5 if h[1].get("links") else 1.0)))
            hits = [h for h in hits if h[0] >= 0.3 * top] or hits
        return hits[:k]

    @staticmethod
    def _name_boost(query: str, hits):
        """Strafkatalog: Tat, deren Name komplett in der Frage vorkommt, nach oben
        ("Drogenbesitz an der Person" schlägt "Drogenbesitz im Haus")."""
        q = set(re.findall(r"\w+", query.lower()))
        def bonus(d):
            m = re.match(r"§\s*\d+\s+Abs\.\s*\d+\s+\w+\s+–\s+(.+)", d["title"])
            if not m:
                return 1.0
            words = [w for w in re.findall(r"\w+", m.group(1).lower()) if len(w) > 2]
            return 1.0 + 0.1 * len(words) if words and all(w in q for w in words) else 1.0
        if hits and not hits[0][1].get("_ref"):
            def absnr(d):
                m = re.match(r"§\s*\d+\s+Abs\.\s*(\d+)", d["title"])
                return int(m.group(1)) if m else 0
            # bei Gleichstand der erste Absatz (Normalfall: KFZ vor Wasser- und Luftfahrzeug)
            hits = sorted(((sc * bonus(d), d) for sc, d in hits), key=lambda h: -h[0])
            groups, out = [], []
            for h in hits:                       # fast gleiche Werte (< 1,5 %) = Gleichstand
                if groups and h[0] >= groups[-1][0][0] * 0.985:
                    groups[-1].append(h)
                else:
                    groups.append([h])
            for g in groups:
                out += sorted(g, key=lambda h: absnr(h[1])) if all(absnr(x[1]) for x in g) else g
            hits = out
            top = hits[0][0]
            if top > 1.0:                        # Skala beibehalten (0..1)
                hits = [(sc / top, d) for sc, d in hits]
        return hits

    def _search(self, query: str, k: int = 3) -> list[tuple[float, dict]]:
        syn = self.synonyms(query)
        sw = self._scores(self.w, word_tokens(query), word_tokens(syn))
        sg = self._scores(self.g, gram_tokens(query), gram_tokens(syn))
        st = self._scores(self.t, word_tokens(query) + gram_tokens(query), word_tokens(syn) + gram_tokens(syn))
        comb = {}
        for i in set(sw) | set(sg) | set(st):
            comb[i] = 0.4 * sw.get(i, 0) + 0.3 * sg.get(i, 0) + 0.3 * st.get(i, 0)

        # Zahlen in der Frage einer Spanne in der Überschrift zuordnen ("60 km/h" -> "51 - 100 km/h")
        nums = [int(n) for n in re.findall(r"\b(\d{1,5})\b", query)]
        if nums:
            for i in list(comb):
                head = self.docs[i]["title"].split("–", 1)[-1]
                for a, b in re.findall(r"(\d+)\s*-\s*(\d+)", head):
                    if any(int(a) <= n <= int(b) for n in nums):
                        comb[i] += 0.5
                for a in re.findall(r"ab\s+(\d+)", head):
                    if any(n >= int(a) for n in nums):
                        comb[i] += 0.3
        best = sorted(comb.items(), key=lambda x: -x[1])[:k]
        hits = [(sc, self.docs[i]) for i, sc in best]

        # Paragraphen-Nennung ("Paragraph 7 StPO"): den GANZEN Paragraphen als ersten Treffer zeigen
        ref = paragraph_ref(query)
        if re.search(r"paragra|§|artikel|\bpara\b", query, re.I):
            tr = self.title_ref(query)
            # Nummer verhört ("Paragraph A") oder falsch ("Paragraph 1 Globale Durchsuchungsbeschlüsse"):
            # der genannte Titel zählt
            if tr and (not ref or (ref[0] != tr[0] and (ref[2] in (None, tr[1])))):
                ref = (tr[0], ref[1] if ref else None, tr[1])
        if ref:
            whole = self.paragraph(*ref, prefer=[d["book"] for _, d in hits])
            if whole:
                titles = whole.pop("_parts")
                whole["n_parts"] = len(titles)
                hits = [(2.0, whole)] + [(sc, d) for sc, d in hits if (d["book"], d["title"]) not in titles]
                hits = hits[:k]
            elif ref[2]:
                # Gesetz genannt, Paragraph gibt es dort aber nicht -> ehrlich sagen statt etwas anderes anzuzeigen
                law = ref[2][4:] if ref[2].startswith("StK:") else ref[2].strip("[]")
                where = f"§ {ref[0]}" + (f" Abs. {ref[1]}" if ref[1] else "") + f" {law}"
                miss = {"book": "", "title": f"{where} nicht gefunden",
                        "text": f"{where} gibt es in den geladenen Gesetzen nicht. Vielleicht falsch verstanden – "
                                f"unten stehen die Stellen, die am besten zur Frage passen.",
                        "notfound": True, "_ref": True, "source": ""}
                hits = [(2.0, miss)] + hits[: k - 1]
        return hits

    def _void_ref(self, pat, num, absatz, book, stk_code=None) -> dict | None:
        """Ist der gefragte Paragraph/Absatz entfallen? Dann das sagen (statt 'nicht gefunden')."""
        for d in self.void:
            if not pat.match(d["title"]) or (book and book.lower() not in d["book"].lower()):
                continue
            if stk_code and not re.search(rf"\b{re.escape(stk_code)}\b", d["title"]):
                continue
            if absatz and not re.search(rf"Abs\.?\s*{re.escape(absatz)}\b", d["title"]):
                if re.search(r"Abs\.", d["title"]):
                    continue                     # anderer Absatz
            name = re.sub(r"\s*–\s*ENTF\w*$", "", d["title"]).strip()
            name = re.sub(r"\bENTF\w*", "", name).strip()
            name = re.sub(r"\s*–\s*(Abs\.)", r" \1", name)
            if absatz and f"Abs. {absatz}" not in name:
                name += f" Abs. {absatz}"
            code = re.search(r"\[(\w+)\]", d["book"])
            if code and not re.search(r"\b(StGB|StVO|BtMG|JFG|GeSt)\b", name):
                name += f" {code.group(1)}"
            return {"book": d["book"], "title": name, "text": f"{name} ist entfallen, das gilt nicht mehr.",
                    "void": True, "_ref": True, "_parts": {(d["book"], d["title"])}, "source": d.get("source", "")}
        return None

    def paragraph(self, num: str, absatz: str | None, book: str | None, prefer=()) -> dict | None:
        """Fasst alle Absätze eines Paragraphen (bzw. eines Artikels) zu einem Treffer zusammen."""
        pat = re.compile(rf"^(?:§+|art\.?|artikel)\s*0*{re.escape(num)}(?![\d]|[a-z]\b)", re.I)  # § 26 ≠ § 26a
        stk_code = None
        if book and book.startswith("StK:"):        # Strafkatalog-Zeilen eines bestimmten Gesetzes (z. B. BtMG)
            stk_code, book = book[4:], "[StGB]"
        groups: dict[str, list[dict]] = {}
        for d in self.docs:
            if pat.match(d["title"]) and (book is None or book.lower() in d["book"].lower()):
                groups.setdefault(d["book"], []).append(d)
        if not groups:
            return self._void_ref(pat, num, absatz, book, stk_code)
        # ohne genanntes Gesetz: das Buch nehmen, das die Suche ohnehin oben hatte
        order = [b for b in prefer if b in groups] + list(groups)
        bk = order[0]
        parts = groups[bk]
        # Strafkatalog enthält Zeilen aus mehreren Gesetzen ("§ 3 Abs. 15 StGB", "§ 3 Abs. 15 StVO"):
        # nach dem genannten Gesetz filtern
        code = stk_code or (book or "").strip("[]")
        if stk_code and not any(re.search(rf"\b{re.escape(code)}\s+–", d["title"]) for d in parts):
            return None                              # z. B. "§ 9 BtMG" gibt es nicht - nicht still das StGB nehmen
        if code and any(re.search(rf"\b{re.escape(code)}\b", d["title"]) for d in parts):
            parts = [d for d in parts if re.search(rf"\b{re.escape(code)}\b", d["title"])]
        elif any(re.search(r"\b(StGB|StVO|BtMG|LuftVO)\s+–", d["title"]) for d in parts):
            own = re.search(r"\[(\w+)\]", bk)
            if own and any(re.search(rf"\b{own.group(1)}\s+–", d["title"]) for d in parts):
                parts = [d for d in parts if re.search(rf"\b{own.group(1)}\s+–", d["title"])]
        if absatz:
            sel = [d for d in parts if re.search(rf"(?:Abs\.?\s*|–\s*{re.escape(num)}\.|§\s*\d+\s+Abs\.\s*){re.escape(absatz)}\b",
                                                  d["title"])]
            if not sel:
                gone = self._void_ref(pat, num, absatz, bk, stk_code)
                if gone:
                    return gone
                # Absatz gibt es im Gesetz nicht: vielleicht die Strafkatalog-Zeile ("§ 3 Abs. 4 StVO")
                if not stk_code and code in ("StVO", "JFG", "GeSt", "StGB"):
                    alt = self.paragraph(num, absatz, f"StK:{code}") if code != "StGB" else None
                    if alt:
                        return alt
                return None
            parts = sel
        if len(parts) == 1:                # genau ein Absatz / eine Strafkatalog-Zeile: Original-Treffer
            return dict(parts[0], _ref=True, _parts={(parts[0]["book"], parts[0]["title"])})
        head = re.split(r"\s+–\s+(?:Abs\.|\d+\.\d+)", parts[0]["title"])[0]
        if " | " in parts[0]["text"]:      # Strafkatalog-Tabelle: Zeilen kurz auflisten (Tat: Strafen)
            head = parts[0]["text"].split(". Grund:", 1)[0].replace(" - ", " – ")
            lines = []
            for d in parts:
                f = dict(x.split(": ", 1) for x in d["text"].split(" | ") if ": " in x)
                strafe = ", ".join(x for x in (f.get("Haftstrafe") and f"{f['Haftstrafe']} HE",
                                               f.get("Geldstrafe") and f"Geldstrafe {f['Geldstrafe']}") if x)
                lines.append(f"{d['title'].split('–', 1)[-1].strip()}: {strafe or f.get('Beschreibung', '')}")
        else:
            lines = [(d["title"].split("–", 1)[1].strip() + ": " if "–" in d["title"] and len(parts) > 1 else "") + d["text"]
                     for d in parts]
        text = "\n".join(lines)
        if len(text) > 4000:
            text = text[:4000].rsplit("\n", 1)[0] + "\n…"
        title = head + (f" Abs. {absatz}" if absatz and f"Abs. {absatz}" not in head and len(parts) < len(groups[bk]) else "")
        return {"book": bk, "title": title, "text": text, "source": parts[0].get("source", ""),
                "whole": True, "_ref": True, "table": " | " in parts[0]["text"], "_parts": {(d["book"], d["title"]) for d in parts}}

    def snippet(self, doc: dict, query: str, length: int = 320) -> str:
        """Ausschnitt rund um die meisten Treffer-Wörter."""
        text = doc["text"]
        if len(text) <= length:
            return text
        qs = {word_tokens(w)[0] for w in words(self.expand(query)) if word_tokens(w)}
        best_pos, best_hits = 0, -1
        for m in re.finditer(r"\S+", text):
            window = text[m.start(): m.start() + length]
            hits = sum(1 for t in word_tokens(window) if t in qs)
            if hits > best_hits:
                best_pos, best_hits = m.start(), hits
        start = max(0, best_pos - 40)
        return ("…" if start else "") + text[start: start + length] + "…"


    # ------------------------------------------------------------------ Antwort heraussuchen
    def answer(self, query: str, hits: list[tuple[float, dict]]) -> tuple[str, dict] | None:
        """
        Sucht aus den besten Treffern den EINEN Satz (bzw. die Strafkatalog-Zeile) heraus,
        der die Frage am direktesten beantwortet. Es wird nichts umformuliert.
        """
        if not hits:
            return None
        ql = query.lower()
        q_words = set(word_tokens(self.expand(query)))
        q_grams = set(gram_tokens(query))
        want_number = bool(re.search(r"wie (viel|viele|lange|hoch|oft|alt)|wieviel|ab welche|welche[rnms]? "
                                     r"(rang|kanal|funk|stufe|frequenz)|ab wann|bis wann|wie schnell|anzahl|prozent|"
                                     r"stunden|minuten|tage|hafteinheiten", ql))
        want_time = bool(re.search(r"wie lange|dauer|frist|wann muss|bis wann|zeitraum", ql))
        want_rank = "rang" in ql or "dienstgrad" in ql
        want_cond = bool(re.search(r"\b(wann|unter welchen|welche voraussetzung|bedingung|darf|dürfen|muss|müssen)\b", ql))
        want_includes = wants_includes(query)
        want_penalty = bool(re.search(r"straf|kostet|bußgeld|busgeld|haft|geld|bekommt|kriegt|passiert", ql))

        if hits[0][1].get("void") or hits[0][1].get("notfound"):
            return (hits[0][1]["text"], hits[0][1])
        if hits[0][1].get("_ref"):
            hits = hits[:1]          # nach einem bestimmten Paragraphen gefragt: nur der zählt
            d = hits[0][1]
            rest = PARA_RE.sub(" ", query.lower())
            for pat, _ in LAW_NAMES:
                rest = re.sub(rf"\b(?:{pat})\b", " ", rest)
            rest_words = [w for w in word_tokens(rest) if w not in
                          {"absatz", "abs", "regelt", "steht", "besagt", "erklar", "erklaer", "bedeutet", "sagt", "geht", "inhalt", "mal"}]
            if len(rest_words) < 2 and " | " not in d["text"] and not d.get("whole"):
                first = sentences(d["text"])
                if first:
                    return (f"{d['title']}: {first[0]}", d)
        if hits[0][1].get("whole"):
            d = hits[0][1]
            if d.get("table"):       # Strafkatalog-Kapitel: die Taten aufzählen
                items = []
                for l in d["text"].split("\n"):
                    if ":" in l:
                        name, strafe = l.split(":", 1)
                        items.append(f"{name.strip()} ({strafe.strip().replace('Geldstrafe ', '')})")
                topic = d["title"].split("–", 1)[-1].strip()
                return (f"{d['title'].split('–')[0].strip()} regelt Straftaten zum Thema {topic}, z. B. "
                        + ", ".join(items[:7]) + (" … (alle Taten unten)" if len(items) > 7 else ""), d)
            return (paragraph_summary(d), d)
        top = hits[0][0] or 1
        best = None
        for rank, (sc, d) in enumerate(hits):
            # Strafkatalog-Zeile: Antwort = Grund + die Strafen
            if " | " in d["text"] and re.search(r"(Geldstrafe|Haftstrafe):", d["text"]):
                fields = dict(p.split(": ", 1) for p in d["text"].split(" | ") if ": " in p)
                grund = d["title"].split("–", 1)[-1].strip()
                if re.fullmatch(r"\d+", fields.get("Haftstrafe", "x")):
                    fields["Haftstrafe"] += " HE"
                parts = [f"{k}: {fields[k]}" for k in ("Haftstrafe", "Geldstrafe", "Beschlagnahmung") if k in fields]
                cands = [f"{grund} → " + " | ".join(parts)] if parts else []
                if cands and d.get("links"):
                    if want_includes:      # "Was beinhaltet …?" -> die Verweise zuerst, als ganzer Satz
                        cands = [f"Bei {grund}: " + includes_sentence(d) + "  → " + " | ".join(parts)]
                    else:
                        cands = [cands[0] + link_suffix(d)]
                table = True
            else:
                cands = sentences(d["text"])
                table = False
            for s in cands:
                sw = set(word_tokens(s))
                overlap = sum(self.w.idf.get(t, 0) for t in q_words & sw)
                overlap += 0.15 * sum(self.g.idf.get(t, 0) for t in q_grams & set(gram_tokens(s)))
                score = 1.0 * sc / top + 0.08 * overlap - 0.08 * rank
                if want_time and re.search(r"\d+\s*(Tag|Stunde|Minute|Woche|Monat|Sekunde)", s):
                    score += 0.4
                if want_number and re.search(r"\d", s):
                    score += 0.35
                if want_rank and re.search(r"\bRang\s*\d", s):
                    score += 0.5
                if want_cond and re.search(r"\b(wenn|sofern|nur|bei|ab|sobald|soweit|solange)\b", s):
                    score += 0.15
                if want_penalty and table:
                    score += 0.4
                if best is None or score > best[0]:
                    best = (score, s, d)
        return (best[1], best[2]) if best else None


if __name__ == "__main__":
    idx = LawIndex()
    q = " ".join(sys.argv[1:]) or "fahren ohne führerschein strafe"
    hits = idx.search(q, 5)
    ans = idx.answer(q, hits)
    if ans:
        print(f"ANTWORT: {ans[0]}\n   (Quelle: {ans[1]['book']} · {ans[1]['title']})\n")
    for sc, d in hits:
        print(f"[{sc:.2f}] {d['book']} | {d['title']}\n    {idx.snippet(d, q)}\n")
