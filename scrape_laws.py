"""
Lädt alle Gesetze und speichert sie, in einzelne Paragraphen/Absätze/Tabellenzeilen
aufgeteilt, in laws.json.

Standard (ohne Argumente):
  python scrape_laws.py
    -> alle Gesetzbücher von gov.gvmp.de (über deren API) + alle .txt-Dateien im Ordner "gesetze"

Weitere Möglichkeiten:
  python scrape_laws.py --no-gvmp --txt gesetze        nur eigene .txt-Dateien
  python scrape_laws.py https://andere-seite.de/gesetze [--follow]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (law-lookup-tool)"}
HERE = Path(__file__).parent
OUT = HERE / "laws.json"

GVMP_API = "https://gov.gvmp.de/api/apiGesetze.php?law={}"
GVMP_LAWS = {
    "gg": "Grundgesetz [GG]",
    "stgb": "Strafkatalog [StGB]",
    "stpo": "Strafprozessordnung [StPO]",
    "arbschg": "Arbeitsschutzgesetz [ArbSchG]",
    "gest": "Gewerberecht / Steuerrecht [GeSt]",
    "bdg": "Beamtendienstgesetz [BDG]",
    "pr": "Patentrecht",
    "stvo": "Straßenverkehrsordnung [StVO]",
    "luftvo": "Flughafen- und Luftverkehrsverordnung [LuftVO]",
    "jfg": "Jagd- und Fischereigesetz [JFG]",
    "zr": "Zivilrecht [ZR]",
    "sg": "Hausordnung Staatsgefängnis",
    "rg": "Hausordnung Regierungsgebäude",
}

# Neuer Paragraph: "§ 12", "§12a", "Art. 3", "Artikel 3"
SECTION_RE = re.compile(r"^\s*(§+\s*\d+[a-zA-Z]?|Art(?:ikel|\.)?\s*\d+[a-zA-Z]?)\b")
# Unterpunkt eines Paragraphen: "Abs. 2", "Abs. 1.1", "14.1"
SUB_RE = re.compile(r"^(Abs\.\s*\d+(?:\.\d+)?|\d{1,2}\.\d{1,2})\s+(.*)$")
META_RE = re.compile(r"^(Zuletzt aktualisiert|Von:|Gültig ab)", re.I)
BOOK_RE = re.compile(r"(gesetz|verordnung|ordnung|katalog|kodex|StVO|BtMG|WaffG)", re.I)
SEP_CELL = re.compile(r"^:?-{2,}:?$")


# --------------------------------------------------------------------------- Aufteilen
AGB_HEAD = re.compile(r"^allgemeine\s+(?:gesetzliche\s+)?bestimmungen$", re.I)
AGB_BOOK = "Allgemeine gesetzliche Bestimmungen [AgB] (Strafkatalog)"


def split_sections(lines, source, default_book, detect_books=False, bold_sections=False):
    """
    Zeilen-Marker:  '### X' = Kapitel-Überschrift,  '@@ X' = fett gedruckte Zeile,
                    '| a | b |' = Tabellenzeile.
    """
    out = []
    book, chapter, parent = default_book, "", None
    cur_title, cur_body = None, []
    header = None

    def flush():
        nonlocal cur_title, cur_body
        body = [b for b in cur_body if b]
        if not body and cur_title and re.search(r"entf(?:ä|ae)llt", cur_title, re.I):
            body = ["Entfällt"]                 # "§ 6 ENTFÄLLT" ohne Text
        if body or cur_title:
            out.extend(chunk(book, cur_title or chapter, body, source))
        cur_title, cur_body = None, []

    for raw in lines:
        line = raw.strip()
        if not line or META_RE.match(line):
            continue

        # ---- Tabellen (Strafkatalog): jede Zeile wird ein eigener Treffer
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if header is None:
                flush()
                header = cells
                continue
            if all(SEP_CELL.match(c) or not c for c in cells):
                continue
            grund_i = next((i for i, h in enumerate(header) if h.lower() == "grund"), 1)
            grund = cells[grund_i] if grund_i < len(cells) else ""
            parts = [f"{h}: {v}" for h, v in zip(header[1:], cells[1:]) if v and v not in ("-", "–")]
            out.append({
                "book": book,
                "title": f"{cells[0]} – {grund}".strip(" –"),
                "text": (f"{chapter}. " if chapter else "") + " | ".join(parts),
                "source": source,
            })
            continue
        header = None

        is_heading = line.startswith("### ")
        is_bold = line.startswith("@@ ")
        clean = line[4:].strip() if is_heading else line[3:].strip() if is_bold else line

        # Paragraph-Überschrift: fett/Überschrift, oder kurze Zeile ohne Satzende (z.B. "§ 14 Hausdurchsuchungen")
        if SECTION_RE.match(clean) and (is_heading or is_bold or (len(clean) < 100 and not clean.endswith("."))):
            flush()
            if is_heading:
                chapter = clean
                if book == AGB_BOOK:      # nach den AgB beginnen die Strafkatalog-Tabellen
                    book = default_book
            parent = cur_title = clean[:160]
            continue

        if is_heading and AGB_HEAD.match(clean):
            # Strafkatalog-Seite: aufklappbarer Teil "Allgemeine gesetzliche Bestimmungen" (= "AgB" in Verweisen)
            flush()
            book, chapter, parent = AGB_BOOK, "", None
            continue

        if is_heading:
            flush()
            if detect_books and BOOK_RE.search(clean) and len(clean) < 90:
                book, chapter, parent = clean, "", None
            else:
                chapter = parent = cur_title = clean
            continue

        if is_bold and bold_sections:
            flush()
            parent = cur_title = clean.rstrip(":")
            continue

        m = SUB_RE.match(clean)
        if m and parent:
            flush()
            cur_title = f"{parent} – {m.group(1)}"
            cur_body = [m.group(2)]
            continue

        cur_body.append(clean.rstrip(":") + ":" if is_bold else clean)
    flush()
    return out


def chunk(book, title, body_lines, source, max_len=900, target=650):
    """Sehr lange Abschnitte an Zeilengrenzen in kleinere Stücke teilen."""
    text = " ".join(body_lines)
    if len(text) <= max_len:
        return [{"book": book, "title": title or "", "text": text, "source": source}]
    res, buf = [], []
    for ln in body_lines:
        if buf and len(" ".join(buf)) + len(ln) > target:
            res.append(" ".join(buf))
            buf = []
        buf.append(ln)
    if buf:
        res.append(" ".join(buf))
    return [{"book": book, "title": (title or "") + (f" (Teil {i + 1})" if len(res) > 1 else ""),
             "text": t, "source": source} for i, t in enumerate(res)]


# --------------------------------------------------------------------------- gov.gvmp.de
def gvmp_markdown_to_lines(md: str) -> list[str]:
    md = md.replace("\r", "").replace("\t", " ")
    md = re.sub(r"<summary>\s*(?:<b>)?(.*?)(?:</b>)?\s*</summary>", r"\n### \1\n", md, flags=re.S)
    md = re.sub(r"<br\s*/?>", " ", md)
    md = re.sub(r"</?[a-zA-Z][^>]*>", "", md)
    lines = []
    for ln in md.split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith("#") and not ln.startswith("### "):
            ln = ln.lstrip("#").strip()
        m = re.fullmatch(r"\*\*(.+?)\*\*:?", ln)
        if m:
            ln = "@@ " + m.group(1).strip()
        elif not ln.startswith("|"):
            ln = re.sub(r"^[*\-]\s+", "• ", ln).replace("**", "")
        lines.append(ln)
    return lines


def fetch_gvmp() -> list[dict]:
    secs = []
    for code, name in GVMP_LAWS.items():
        url = GVMP_API.format(code)
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            print(f"[!] {name}: {e}")
            continue
        md = "\n\n".join(item.get("html", "") for item in data)
        lines = gvmp_markdown_to_lines(md)
        has_paragraphs = any(l.startswith("@@ ") and SECTION_RE.match(l[3:]) for l in lines)
        s = split_sections(lines, f"https://gov.gvmp.de/gesetze/{code}", name,
                           bold_sections=not has_paragraphs)
        print(f"[gvmp] {name}: {len(s)} Abschnitte")
        secs += s
    return secs


# --------------------------------------------------------------------------- generische Webseiten
def html_to_lines(html: str) -> tuple[str, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "noscript", "header"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    lines = []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "h5", "p", "li", "td", "th", "pre", "blockquote", "dt", "dd"]):
        if el.find(["p", "li", "h1", "h2", "h3", "h4", "td"]):
            continue
        t = el.get_text(" ", strip=True)
        if t:
            lines.append(("### " + t) if el.name.startswith("h") else t)
    if not lines:
        lines = [l.strip() for l in soup.get_text("\n").splitlines() if l.strip()]
    return title, lines


def fetch_url(url: str):
    m = re.search(r"docs\.google\.com/document/d/([\w-]+)", url)
    if m:
        r = requests.get(f"https://docs.google.com/document/d/{m.group(1)}/export?format=txt", headers=HEADERS, timeout=30)
        r.raise_for_status()
        r.encoding = "utf-8"
        return "Google Doc", r.text.splitlines(), ""
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"
    if "html" not in r.headers.get("content-type", "html"):
        return url, r.text.splitlines(), ""
    title, lines = html_to_lines(r.text)
    return title, lines, r.text


def same_site_links(base_url: str, html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    host = urlparse(base_url).netloc
    links = []
    for a in soup.find_all("a", href=True):
        u = urljoin(base_url, a["href"]).split("#")[0]
        if urlparse(u).netloc == host and u not in links and u != base_url \
                and not re.search(r"\.(png|jpe?g|gif|pdf|zip|css|js)$", u, re.I):
            links.append(u)
    return links


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*", help="weitere URL(s) mit Gesetzestexten")
    ap.add_argument("--follow", action="store_true", help="Links derselben Domain eine Ebene tief mitladen")
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--txt", default=str(HERE / "gesetze"), help="Ordner mit .txt-Dateien (Dateiname = Gesetzbuch)")
    ap.add_argument("--no-gvmp", action="store_true", help="gov.gvmp.de nicht laden")
    args = ap.parse_args()

    all_sections = []
    if not args.no_gvmp:
        all_sections += fetch_gvmp()

    txt_dir = Path(args.txt)
    if txt_dir.is_dir():
        for f in sorted(txt_dir.glob("*.txt")):
            lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
            secs = split_sections(lines, str(f.name), f.stem)
            print(f"[txt] {f.name}: {len(secs)} Abschnitte")
            all_sections += secs

    queue, seen = list(args.urls), set()
    while queue and len(seen) < args.max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            title, lines, html = fetch_url(url)
        except Exception as e:
            print(f"[!] {url}: {e}")
            continue
        secs = split_sections(lines, url, title, detect_books=True)
        print(f"[web] {url}: {len(secs)} Abschnitte")
        all_sections += secs
        if args.follow and html and url in args.urls:
            queue += same_site_links(url, html)

    uniq, keys = [], set()
    for s in all_sections:
        k = (s["book"], s["title"], s["text"][:200])
        void = re.search(r"entf(?:ä|ae)llt|entfallen", s["title"] + " " + s["text"][:20], re.I)
        if void and len(s["text"]) <= 10:
            s["text"] = "Entfällt"              # entfallene Paragraphen merken, damit man das sagen kann
        if k not in keys and (len(s["text"]) > 10 or void):
            keys.add(k)
            uniq.append(s)

    if not uniq:
        print("Nichts gefunden.")
        sys.exit(1)
    OUT.write_text(json.dumps(uniq, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nFertig: {len(uniq)} Abschnitte -> {OUT}")


if __name__ == "__main__":
    main()
