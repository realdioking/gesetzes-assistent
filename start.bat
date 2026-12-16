@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem --- Aus einem Archiv (WinRAR/ZIP) heraus gestartet? Dann landet alles in einem Temp-Ordner. ---
set "HERE=%~dp0"
if exist "update_quelle.txt" goto :ordner_ok
if /i not "%HERE:\AppData\Local\Temp\=%"=="%HERE%" goto :archiv
if /i not "%HERE:.rar\=%"=="%HERE%" goto :archiv
if /i not "%HERE:.zip\=%"=="%HERE%" goto :archiv

:ordner_ok
if not exist ".venv\Scripts\python.exe" goto :nosetup
".venv\Scripts\python.exe" -c "import sys" >nul 2>nul || goto :nosetup
rem Alles in EINER Zeile: der Updater darf start.bat ersetzen, ohne dass cmd durcheinanderkommt
".venv\Scripts\python.exe" launcher.py %* & pause & exit /b 0

:nosetup
echo Bitte zuerst setup.bat ausfuehren (einmalig).
pause
exit /b 1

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

