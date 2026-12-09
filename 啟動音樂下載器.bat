@echo off
cd /d "%~dp0"
if "%~1"=="--debug" (
    set YTDL_DEBUG=1
    "%~dp0.venv\Scripts\python.exe" "%~dp0app.py"
    pause
    exit /b
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py"
