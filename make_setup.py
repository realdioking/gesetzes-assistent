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
rem Alles, was zum Programm gehoert (bei normaler Installation der ganze Ordner GesetzesAssistent)
set "BASIS=%LOCALAPPDATA%\GesetzesAssistent"
if defined GA_ZIEL set "BASIS=%GA_ZIEL%"

if exist "%ZIEL%\start.bat" goto :installiert

echo ================================================================
echo   Gesetzes-Assistent - Installation
echo   Ordner: %ZIEL%
echo   Das dauert beim ersten Mal 10-20 Minuten (KI-Modell ca. 3 GB).
echo ================================================================
echo.

rem --- 1. Programm herunterladen (immer die neueste Version) ---
:installieren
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

rem =================================================================== schon installiert
:installiert
echo Der Gesetzes-Assistent ist auf diesem PC schon installiert.
echo.
echo   [D]  Deinstallieren - alles loeschen, was dazugehoert
echo   [R]  Reparieren / auf neuesten Stand bringen (Einstellungen und Gedaechtnis bleiben)
echo   [A]  Abbrechen
echo.
choice /c dra /n /m "Auswahl (D/R/A): "
if errorlevel 3 exit /b 0
if errorlevel 2 goto :installieren

echo.
echo Das loescht:
echo   - das Programm mit allen Bibliotheken   (%BASIS%)
echo   - Einstellungen und das Gedaechtnis      (%APPDATA%\GesetzesAssistent)
echo   - die Spracherkennungs-Modelle und die Desktop-Verknuepfung
choice /c jn /n /m "Wirklich alles loeschen? (J/N): "
if errorlevel 2 exit /b 0
set "KI=n"
echo.
echo Die lokale KI (Ollama + Modell, ca. 3 GB) kann auch fuer andere Programme genutzt werden.
choice /c jn /n /m "Auch die KI loeschen? (J/N): "
if not errorlevel 2 set "KI=j"

echo.
echo Beende den laufenden Assistenten...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-CimInstance Win32_Process | Where-Object { ($_.Name -match '^(python|pythonw|cmd)\.exe$') -and $_.ProcessId -ne $PID -and" ^
  "(($_.ExecutablePath -like ($env:BASIS+'*')) -or ($_.Name -eq 'cmd.exe' -and $_.CommandLine -like ('*'+$env:ZIEL+'\start.bat*'))) } |" ^
  "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Start-Sleep 2"

echo Loesche Programm, Einstellungen und Gedaechtnis...
rmdir /s /q "%BASIS%" 2>nul
if exist "%BASIS%" (
  rem Windows gibt Dateien beendeter Programme manchmal erst kurz danach frei
  powershell -NoProfile -Command "Start-Sleep 4"
  rmdir /s /q "%BASIS%" 2>nul
)
rmdir /s /q "%APPDATA%\GesetzesAssistent" 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Remove-Item -Force -ErrorAction SilentlyContinue ([Environment]::GetFolderPath('Desktop')+'\Gesetzes-Assistent.lnk');" ^
  "Get-ChildItem -Directory -ErrorAction SilentlyContinue (Join-Path $env:USERPROFILE '.cache\huggingface\hub') -Filter 'models--*faster-whisper*' |" ^
  "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue"

if /i "%KI%"=="j" (
  echo Loesche die KI...
  if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" rm gemma3:4b >nul 2>nul
  taskkill /f /im "ollama app.exe" >nul 2>nul
  taskkill /f /im ollama.exe >nul 2>nul
  winget uninstall -e --id Ollama.Ollama --silent --accept-source-agreements >nul 2>nul
)

echo.
if exist "%BASIS%" (
  echo [!] Ein paar Dateien waren noch in Benutzung: %BASIS%
  echo     Bitte alle Fenster des Assistenten schliessen und das Setup nochmal starten.
) else (
  echo ================================================================
  echo   Deinstalliert. Zum Neuinstallieren diese Setup-Datei
  echo   einfach nochmal starten.
  echo ================================================================
)
echo   ^(Python bleibt installiert, das nutzen auch andere Programme.^)
pause
exit /b 0

:::DATEN:::
"""


DEFAULT_REPO = "realdioking/gesetzes-assistent"


def repo_name() -> str:
    """Woher die Updates kommen: eigene Einstellung, sonst die der Installation, sonst das Original-Projekt."""
    if "--quelle" in sys.argv:
        return sys.argv[sys.argv.index("--quelle") + 1]
    for name in ("update_quelle_eigene.txt", "update_quelle.txt"):
        try:
            v = (HERE / name).read_text(encoding="utf-8").strip()
            if v:
                return v
        except Exception:
            pass
    return DEFAULT_REPO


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
    if with_da and not any("dienstanweisung" in n.lower() for n in names):
        print("[!] Keine Dienstanweisung auf diesem PC vorhanden - die Setup-Datei wird OHNE gebaut.")
    data = base64.b64encode(buf.getvalue()).decode() if names else ""
    lines = [data[i:i + 76] for i in range(0, len(data), 76)]
    text = TEMPLATE.replace("__REPO__", repo_name()) + "\n".join(lines) + "\n"
    OUT.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
    print(f"Fertig: {OUT.name} ({OUT.stat().st_size // 1024} KB)")
    print("Eingebaute Texte:", ", ".join(names) or "keine")


if __name__ == "__main__":
    main()
