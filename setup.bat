@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem --- Aus einem Archiv (WinRAR/ZIP) heraus gestartet? Dann landet alles in einem Temp-Ordner. ---
set "HERE=%~dp0"
rem "setup.bat auto" = vom Installer aufgerufen (Ordner hat der Installer gewaehlt): ohne Pruefung, ohne Pause
set "AUTO=%~1"
if /i "%AUTO%"=="auto" goto :ordner_ok
if /i not "%HERE:\AppData\Local\Temp\=%"=="%HERE%" goto :archiv
if /i not "%HERE:.rar\=%"=="%HERE%" goto :archiv
if /i not "%HERE:.zip\=%"=="%HERE%" goto :archiv

:ordner_ok
rem --- Darf hier geschrieben werden? ---
(echo test> ".schreibtest") 2>nul || goto :keinschreibrecht
del ".schreibtest" >nul 2>nul

set "PYTRY=0"

rem --- echtes Python suchen (nicht den Microsoft-Store-Platzhalter) ---
:findpy
set "PY="
for %%V in (313 312 311 310) do (
  if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
  if not defined PY if exist "C:\Program Files\Python%%V\python.exe" set "PY=C:\Program Files\Python%%V\python.exe"
)
if not defined PY (
  where py >nul 2>nul && for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)"') do set "PY=%%P"
)
if not defined PY if "%PYTRY%"=="0" (
  set "PYTRY=1"
  echo Python fehlt - installiere Python 3.11 ^(einmalig, ca. 1-2 Minuten^)...
  winget install -e --id Python.Python.3.11 --scope user --accept-package-agreements --accept-source-agreements --silent
  goto :findpy
)
if not defined PY (
  echo.
  echo [!] Python konnte nicht installiert werden.
  echo     Bitte von https://www.python.org/downloads/ Python 3.11 installieren
  echo     ^(Haken bei "Add python.exe to PATH"^) und das Setup nochmal starten.
  pause
  exit /b 1
)

echo Benutze Python: %PY%

rem --- Mitkopierte .venv von einem anderen PC funktioniert nicht -> loeschen und neu anlegen ---
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
  if errorlevel 1 (
    echo Alte .venv von einem anderen PC gefunden - wird neu angelegt...
    rmdir /s /q ".venv"
  )
)
if exist ".venv" if not exist ".venv\Scripts\python.exe" rmdir /s /q ".venv"
if exist ".venv\pyvenv.cfg" if not exist ".venv\Scripts\python.exe" (
  echo [!] Der alte Ordner .venv laesst sich nicht loeschen. Bitte .venv von Hand loeschen und setup.bat neu starten.
  pause
  exit /b 1
)

"%PY%" -m venv .venv || (echo Konnte .venv nicht anlegen & pause & exit /b 1)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo Installation fehlgeschlagen & pause & exit /b 1)

rem --- NVIDIA-Grafikkarte? Dann GPU-Bibliotheken dazu (viel schneller) ---
where nvidia-smi >nul 2>nul
if not errorlevel 1 (
  echo NVIDIA-Grafikkarte gefunden - installiere GPU-Beschleunigung...
  ".venv\Scripts\python.exe" -m pip install -r requirements-gpu.txt
) else (
  echo Keine NVIDIA-Grafikkarte gefunden - Programm laeuft auf dem Prozessor ^(etwas langsamer^).
)

rem --- Kostenlose lokale KI (Ollama) fuer Antworten in eigenen Worten ---
set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLLAMA%" (
  echo.
  echo Installiere Ollama ^(kostenlose lokale KI^)...
  winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements --silent
)
if exist "%OLLAMA%" (
  echo Lade KI-Modell herunter ^(einmalig ca. 3 GB, kann dauern^)...
  "%OLLAMA%" pull gemma3:4b
) else (
  echo [!] Ollama konnte nicht installiert werden - Programm laeuft dann ohne KI-Antworten.
)

echo.
echo Lade Gesetze...
".venv\Scripts\python.exe" scrape_laws.py
echo.
if /i "%AUTO%"=="auto" exit /b 0
echo Fertig. Naechster Schritt: start.bat (siehe README.md)
pause
exit /b 0

:archiv
echo.
echo ================================================================
echo  Das Programm wurde direkt aus dem Archiv gestartet.
echo  Bitte zuerst ENTPACKEN:
echo    Rechtsklick auf die .zip/.rar  -^>  "Alle extrahieren..."
echo    (oder in WinRAR: "Entpacken nach...")
echo  z.B. auf den Desktop. Dann im entpackten Ordner setup.bat starten.
echo ================================================================
echo  Ordner jetzt: %HERE%
pause
exit /b 1

:keinschreibrecht
echo.
echo [!] In diesem Ordner darf nicht geschrieben werden:
echo     %HERE%
echo     Bitte den Ordner z.B. auf den Desktop oder nach Dokumente kopieren und dort starten.
pause
exit /b 1
