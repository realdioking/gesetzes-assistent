"""
Baut die EINE Datei zum Verschicken: Gesetzes-Assistent-Setup.bat

Die Setup-Datei
  - lädt das Programm von GitHub (immer die neueste Version),
  - installiert Python, Bibliotheken, die lokale KI und die Gesetze,
  - legt eine Verknüpfung auf dem Desktop an.
Danach hält sich das Programm bei jedem Start selbst aktuell.

Die internen Texte aus "gesetze\\" (Dienstanweisung nur auf Wunsch) stecken direkt in der Setup-Datei
und liegen NICHT öffentlich auf GitHub.

Aufruf:  python make_setup.py [--mit-da]
"""
from __future__ import annotations

import base64
import io
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "Gesetzes-Assistent-Setup.bat"

TEMPLATE = r"""@echo off
chcp 65001 >nul
setlocal
title Gesetzes-Assistent - Installation
set "REPO=__REPO__"
set "ZIEL=%LOCALAPPDATA%\GesetzesAssistent\app"
if defined GA_ZIEL set "ZIEL=%GA_ZIEL%"
set "SELF=%~f0"

echo ================================================================
echo   Gesetzes-Assistent - Installation
echo   Ordner: %ZIEL%
echo   Das dauert beim ersten Mal 10-20 Minuten (KI-Modell ca. 3 GB).
echo ================================================================
echo.

rem --- 1. Programm herunterladen (immer die neueste Version) ---
echo [1/4] Lade Programm herunter...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12';" ^
  "$z=Join-Path $env:TEMP 'ga_setup.zip'; $t=Join-Path $env:TEMP 'ga_setup';" ^
  "$u = if ($env:REPO -like 'http*') { $env:REPO.TrimEnd('/')+'/main.zip' } else { 'https://github.com/'+$env:REPO+'/archive/refs/heads/main.zip' };" ^
  "Invoke-WebRequest -UseBasicParsing $u -OutFile $z;" ^
  "if (Test-Path $t) { Remove-Item -Recurse -Force $t }; Expand-Archive $z $t;" ^
  "$src=(Get-ChildItem $t | Select-Object -First 1).FullName;" ^
  "New-Item -ItemType Directory -Force $env:ZIEL | Out-Null;" ^
  "Copy-Item -Recurse -Force (Join-Path $src '*') $env:ZIEL; Remove-Item -Recurse -Force $t,$z"
if errorlevel 1 (
  echo.
  echo [!] Download fehlgeschlagen. Bitte Internetverbindung pruefen und Setup nochmal starten.
  pause
  exit /b 1
)

rem --- 2. Interne Texte (in dieser Datei eingebaut) ---
echo [2/4] Packe interne Texte aus...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; $l=Get-Content -LiteralPath $env:SELF; $i=[array]::IndexOf($l,':::DATEN:::');" ^
  "if ($i -ge 0 -and $i -lt $l.Count-1) { $b=[Convert]::FromBase64String(($l[($i+1)..($l.Count-1)] -join ''));" ^
  "$z=Join-Path $env:TEMP 'ga_texte.zip'; [IO.File]::WriteAllBytes($z,$b);" ^
  "$g=Join-Path $env:ZIEL 'gesetze'; New-Item -ItemType Directory -Force $g | Out-Null;" ^
  "Expand-Archive -Force $z $g; Remove-Item $z; (Get-ChildItem $g -Filter *.txt).Name | ForEach-Object { '      ' + $_ } }"
>"%ZIEL%\update_quelle.txt" echo %REPO%

rem --- 3. Python, Bibliotheken, KI, Gesetze ---
echo [3/4] Installiere Python, Bibliotheken, KI und Gesetze...
call "%ZIEL%\setup.bat" auto
if errorlevel 1 (
  echo.
  echo [!] Installation nicht vollstaendig - bitte die Meldung oben an den Ersteller schicken.
  pause
  exit /b 1
)

rem --- 4. Verknuepfung auf dem Desktop ---
echo [4/4] Lege Verknuepfung "Gesetzes-Assistent" auf dem Desktop an...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Gesetzes-Assistent.lnk');" ^
  "$s.TargetPath=Join-Path $env:ZIEL 'start.bat'; $s.WorkingDirectory=$env:ZIEL; $s.IconLocation='shell32.dll,23'; $s.Save()"

echo.
echo ================================================================
echo   Fertig! Starten ueber "Gesetzes-Assistent" auf dem Desktop.
echo   Updates kommen ab jetzt automatisch beim Start.
echo ================================================================
choice /c jn /m "Jetzt starten"
if errorlevel 2 exit /b 0
start "" "%ZIEL%\start.bat"
exit /b 0

:::DATEN:::
"""


def repo_name() -> str:
    if "--quelle" in sys.argv:
        return sys.argv[sys.argv.index("--quelle") + 1]
    try:
        return (HERE / "update_quelle_eigene.txt").read_text(encoding="utf-8").strip()
    except Exception:
        sys.exit("update_quelle_eigene.txt fehlt (z. B. 'name/gesetzes-assistent').")


def main():
    with_da = "--mit-da" in sys.argv
    buf = io.BytesIO()
    names = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted((HERE / "gesetze").glob("*.txt")):
            if "dienstanweisung" in f.name.lower() and not with_da:
                continue
            zf.write(f, f.name)
            names.append(f.name)
    data = base64.b64encode(buf.getvalue()).decode() if names else ""
    lines = [data[i:i + 76] for i in range(0, len(data), 76)]
    text = TEMPLATE.replace("__REPO__", repo_name()) + "\n".join(lines) + "\n"
    OUT.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
    print(f"Fertig: {OUT.name} ({OUT.stat().st_size // 1024} KB)")
    print("Eingebaute Texte:", ", ".join(names) or "keine")


if __name__ == "__main__":
    main()
