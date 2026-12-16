@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Fuer den Ersteller: neue Version fuer alle Nutzer veroeffentlichen
set "MSG="
set /p "MSG=Was ist neu? (kurz): "
".venv\Scripts\python.exe" release.py %MSG%
pause
