@echo off
rem Spusti GUI. Pouziva prilozeny Python v runtime\ (PyQt6, sounddevice, edge-tts).
cd /d "%~dp0"
set "PY=runtime\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" windows_gui.py
if errorlevel 1 (
  echo.
  echo Aplikacia skoncila s chybou. Skontroluj .env a vystup vyssie.
  pause
)
