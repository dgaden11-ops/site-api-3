@echo off
setlocal
cd /d "%~dp0"
echo Installs local packages and downloads the multilingual small model.
echo No recordings are needed for setup.
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt -r audio\requirements.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -X utf8 -m audio.setup_model
if errorlevel 1 goto fail
echo Ready. Open Audio.cmd to transcribe offline.
pause
exit /b 0
:fail
echo Setup failed. Check Python 3.12 x64, storage, and the network.
pause
exit /b 1
