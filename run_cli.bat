@echo off
rem CLI verzia: run_cli.bat --list
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
set "PYTHONPATH="
set "PYTHONHOME="
"%PY%" -E -s cli_translator.py %*
pause
