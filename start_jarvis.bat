@echo off
rem Double-click to start Jarvis (window mode).
cd /d "%~dp0"
set "PY=%~dp0env\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\jarvis-env\Scripts\python.exe"
if not exist "%PY%" (
  echo Jarvis is not installed yet. Double-click "Install Jarvis.bat" first.
  pause
  exit /b 1
)
"%PY%" jarvis.py --gui %*
if errorlevel 1 pause
