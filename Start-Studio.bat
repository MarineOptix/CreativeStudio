@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\.deps;%CD%\studio"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found.
  echo Install Python 3.13 and run setup.ps1.
  pause
  exit /b 1
)

start "" cmd /c "ping -n 3 127.0.0.1 >nul & start http://127.0.0.1:8765"
python "studio\app.py" --port 8765
