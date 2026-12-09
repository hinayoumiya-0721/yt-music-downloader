@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==========================================
echo   YT Music Downloader - Initial Setup
echo ==========================================

rem Find Python. Each check runs on its own line so errorlevel is read after the command, not when a block is parsed.
set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if defined PY_CMD goto :have_python
where python >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto :have_python
echo [ERROR] Python 3 not found. Please install Python 3.10+ first.
pause
exit /b 1

:have_python
if exist ".venv\Scripts\python.exe" goto :venv_ready
echo [1/3] Creating virtual environment: .venv
%PY_CMD% -m venv .venv
if errorlevel 1 goto :venv_failed
goto :install_deps

:venv_ready
echo [1/3] Virtual environment .venv already exists.

:install_deps
echo [2/3] Installing Python dependencies: yt-dlp, mutagen
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :deps_failed

echo [3/3] Checking / downloading portable FFmpeg...
".venv\Scripts\python.exe" setup_env.py
if errorlevel 1 goto :ffmpeg_failed

echo.
echo [DONE] Setup complete! Double-click "啟動音樂下載器.vbs" to launch.
pause
exit /b 0

:venv_failed
echo [ERROR] Failed to create virtual environment.
pause
exit /b 1

:deps_failed
echo [ERROR] Failed to install Python dependencies.
pause
exit /b 1

:ffmpeg_failed
echo [ERROR] Failed to download FFmpeg.
pause
exit /b 1
