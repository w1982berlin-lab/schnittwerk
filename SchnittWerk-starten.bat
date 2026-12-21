@echo off
chcp 65001 >nul
title SchnittWerk
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Erster Start: richte Python-Umgebung ein ...
  python -m venv .venv || goto :fehler
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :fehler
)
echo SchnittWerk startet ... (dieses Fenster offen lassen, zum Beenden schliessen)
start "" http://127.0.0.1:8765
".venv\Scripts\python.exe" -m uvicorn server.app:app --host 127.0.0.1 --port 8765
goto :eof
:fehler
echo.
echo Fehler beim Einrichten. Bitte Claude Bescheid geben.
pause
