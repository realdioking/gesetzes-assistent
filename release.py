"""
Veröffentlicht die aktuelle Version auf GitHub (für den Ersteller, nicht für Nutzer).
Erhöht version.txt, macht einen Commit und lädt ihn hoch. Alle Nutzer bekommen das Update beim nächsten Start.

Aufruf:  python release.py "Was ist neu"
Was nie hochgeladen wird, steht in .gitignore (Dienstanweisung, interne Texte, laws.json, .venv, Gedächtnis).
"""
from __future__ import annotations

import datetime
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def git(*args, check=True) -> str:
    r = subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode != 0:
        sys.exit(f"git {' '.join(args)} fehlgeschlagen:\n{r.stderr or r.stdout}")
    return r.stdout.strip()


def main():
    if not (HERE / ".git").exists():
        sys.exit("Veröffentlichen geht nur beim Ersteller des Programms. Updates bekommst du automatisch beim Start.")
    msg = " ".join(sys.argv[1:]).strip() or "Update"
    today = datetime.date.today().strftime("%Y.%m.%d")
    try:
        old = (HERE / "version.txt").read_text(encoding="utf-8").strip()
    except Exception:
        old = ""
    n = int(old.rsplit(".", 1)[1]) + 1 if old.startswith(today + ".") else 1
    new = f"{today}.{n}"
    (HERE / "version.txt").write_text(new + "\n", encoding="utf-8")

    git("add", "-A")
    # Sicherheitsnetz: interne Texte dürfen nie im Commit landen
    staged = git("diff", "--cached", "--name-only").splitlines()
    bad = [f for f in staged if f.startswith("gesetze/") or f in ("laws.json",) or "dienstanweisung" in f.lower()
           or "setup (" in f.lower() or f.lower().startswith("gesetzes-assistent-setup")]
    if bad:
        git("reset", "-q")
        sys.exit(f"ABBRUCH: interne Dateien wären hochgeladen worden: {bad}")
    git("commit", "-q", "-m", f"Version {new}: {msg}")
    git("push", "-q", "origin", "HEAD:main")
    print(f"Version {new} veröffentlicht ({len(staged)} Dateien). Nutzer bekommen sie beim nächsten Start.")


if __name__ == "__main__":
    main()
