@echo off
setlocal
cd /d "%~dp0"
title Displate Upscaler

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo Python was not found.
  echo.
  echo 1. Go to https://www.python.org/downloads/
  echo 2. Download Python 3.12 for Windows.
  echo 3. On the first installer screen, check "Add python.exe to PATH".
  echo 4. Leave the other options as they are, including tcl/tk, and install.
  echo 5. Double-click this file again.
  echo.
  pause
  exit /b 1
)

%PY% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo Python is too old. Please install Python 3.10 or newer from python.org.
  echo On the installer, check "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo First-time setup. This can take a few minutes.
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Could not create the Python environment.
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Could not install the pieces the app needs.
  echo Check your internet connection, then double-click this file again.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -m displate_upscaler
if errorlevel 1 (
  echo.
  echo The app closed with an error. If a crash-log.txt file appeared next to this file, that is the reason.
  pause
  exit /b 1
)
