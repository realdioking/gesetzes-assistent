@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Baut die EINE Datei zum Verschicken: Gesetzes-Assistent-Setup.bat
echo Die Setup-Datei laedt das Programm aus dem Internet und haelt es danach automatisch aktuell.
echo.
set "DA=n"
set /p "DA=FIB-Dienstanweisung mit einbauen? Nur fuer FIB-Mitglieder! (j/n, Standard n): "
if /i "%DA%"=="j" (".venv\Scripts\python.exe" make_setup.py --mit-da) else (".venv\Scripts\python.exe" make_setup.py)
echo.
echo Diese eine Datei verschicken. Der Empfaenger macht nur einen Doppelklick darauf.
pause
