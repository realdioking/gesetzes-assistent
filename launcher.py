"""
Startet den Gesetzes-Assistenten und hält ihn aktuell:
  1. Gibt es online eine neuere Version? -> herunterladen und Programmdateien ersetzen
  2. Gesetze älter als 3 Tage? -> neu von gov.gvmp.de laden
  3. Programm starten

Woher die Updates kommen, steht in update_quelle.txt (z. B. "name/gesetzes-assistent" auf GitHub).
Ohne Internet wird einfach die vorhandene Version gestartet.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable
# Diese Dateien/Ordner gehören dem Nutzer und werden bei einem Update nie überschrieben
KEEP = {".venv", "laws.json", "gesetze", "update_quelle.txt", "__pycache__"}
LAWS_MAX_AGE = 3 * 24 * 3600


def say(msg: str):
    print(msg, flush=True)


def local_version() -> str:
    try:
        return (HERE / "version.txt").read_text(encoding="utf-8").strip()
    except Exception:
        return "0"


def vkey(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in v.replace("-", ".").split("."))


def file_hash(p: Path) -> str:
    try:
        return hashlib.md5(p.read_bytes()).hexdigest()
    except Exception:
        return ""


def urls(repo: str) -> tuple[str, str]:
    """GitHub "name/projekt" – oder eine eigene Adresse (http…), z. B. zum Testen."""
    if repo.startswith("http"):
        base = repo.rstrip("/")
        return f"{base}/version.txt", f"{base}/main.zip"
    return (f"https://raw.githubusercontent.com/{repo}/main/version.txt",
            f"https://github.com/{repo}/archive/refs/heads/main.zip")


def check_update() -> bool:
    """True, wenn ein Update installiert wurde."""
    try:
        repo = (HERE / "update_quelle.txt").read_text(encoding="utf-8").strip()
    except Exception:
        return False
    if not repo:
        return False
    import requests
    try:
        r = requests.get(urls(repo)[0],
                         params={"t": int(time.time())}, timeout=4)
        if r.status_code != 200:
            return False
        remote = r.text.strip()
    except Exception:
        say("(Keine Verbindung zum Update-Server – starte vorhandene Version.)")
        return False
    if vkey(remote) <= vkey(local_version()):
        return False

    say(f"Update gefunden: Version {local_version()} -> {remote}. Wird geladen…")
    try:
        z = requests.get(urls(repo)[1], timeout=60)
        z.raise_for_status()
        zf = zipfile.ZipFile(io.BytesIO(z.content))
    except Exception as e:
        say(f"[!] Update konnte nicht geladen werden ({e}) – starte vorhandene Version.")
        return False

    old_req = file_hash(HERE / "requirements.txt") + file_hash(HERE / "requirements-gpu.txt")
    old_scraper = file_hash(HERE / "scrape_laws.py")
    root = zf.namelist()[0].split("/")[0] + "/"
    for name in zf.namelist():
        rel = name[len(root):]
        if not rel or name.endswith("/"):
            continue
        top = rel.split("/")[0]
        if top in KEEP or top.startswith("."):
            continue
        dst = HERE / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".neu")
        tmp.write_bytes(zf.read(name))
        os.replace(tmp, dst)

    if file_hash(HERE / "requirements.txt") + file_hash(HERE / "requirements-gpu.txt") != old_req:
        say("Neue Bibliotheken werden installiert…")
        subprocess.call([PY, "-m", "pip", "install", "-q", "-r", str(HERE / "requirements.txt")])
        if shutil.which("nvidia-smi"):
            subprocess.call([PY, "-m", "pip", "install", "-q", "-r", str(HERE / "requirements-gpu.txt")])
    if file_hash(HERE / "scrape_laws.py") != old_scraper:
        refresh_laws(force=True)
    say(f"Update auf Version {remote} fertig.")
    return True


def refresh_laws(force=False):
    laws = HERE / "laws.json"
    age = time.time() - laws.stat().st_mtime if laws.exists() else 1e9
    if not force and age < LAWS_MAX_AGE:
        return
    say("Lade aktuelle Gesetze von gov.gvmp.de…")
    r = subprocess.call([PY, str(HERE / "scrape_laws.py")], cwd=HERE,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if r != 0 and laws.exists():
        say("(Gesetze konnten nicht aktualisiert werden – benutze die vorhandenen.)")


def main():
    os.chdir(HERE)
    if "--kein-update" not in sys.argv:
        updated = check_update()
        refresh_laws()
        if updated:
            # neue Programmdateien in einem frischen Prozess starten
            sys.exit(subprocess.call([PY, str(HERE / "launcher.py"), "--kein-update", *sys.argv[1:]]))
    args = [a for a in sys.argv[1:] if a != "--kein-update"]
    sys.exit(subprocess.call([PY, str(HERE / "live_assistant.py"), *args]))


if __name__ == "__main__":
    main()
