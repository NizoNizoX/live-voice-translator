@echo off
rem Spusti GUI. Python a kniznice su v .venv vedla projektu.
cd /d "%~dp0"
set "PY=.venv\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=pythonw.exe"
set "PYTHONPATH="
set "PYTHONHOME="
start "" "%PY%" -E -s windows_gui.py
if errorlevel 1 (
  echo.
  echo Aplikacia skoncila s chybou. Skontroluj .env a vystup vyssie.
  pause
)
