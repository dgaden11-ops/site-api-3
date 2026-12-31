@echo off
setlocal
cd /d "%~dp0"
set "PY=python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -X utf8 server.py --open
if errorlevel 1 pause
