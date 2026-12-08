@echo off
setlocal
cd /d "%~dp0"
title Build Displate Upscaler

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo Python was not found.
  echo Install Python 3.12 from https://www.python.org/downloads/
  echo and check "Add python.exe to PATH" on the first installer screen.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating a local Python environment...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Could not create the Python environment.
    pause
    exit /b 1
  )
)

echo Installing the app and the build tool...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt -r requirements-build.txt
if errorlevel 1 (
  echo Could not install the build tools. Check your internet connection and try again.
  pause
  exit /b 1
)

if not exist "assets\displate-upscaler.ico" (
  echo The app icon is missing: assets\displate-upscaler.ico
  echo From this folder, run: python scripts\make_icon.py
  pause
  exit /b 1
)

echo Building. This can take several minutes. The exe uses assets\displate-upscaler.ico.
".venv\Scripts\python.exe" -m PyInstaller --noconfirm DisplateUpscaler.spec
if errorlevel 1 (
  echo The build failed.
  pause
  exit /b 1
)

echo.
echo The app is in this folder:
echo   dist\DisplateUpscaler\
echo.
echo Copy that whole folder somewhere easy, for example:
echo   D:\DisplateUpscaler\
echo Then double-click DisplateUpscaler.exe inside it.
echo You can zip the folder if you want to move it to another PC.
echo.
pause
