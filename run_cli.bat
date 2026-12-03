@echo off
rem CLI verzia: run_cli.bat --list
cd /d "%~dp0"
set "PY=runtime\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" cli_translator.py %*
pause
