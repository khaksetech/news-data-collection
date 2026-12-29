@echo off
title Market News Hub
cd /d "%~dp0"
if not exist app.py (
  echo Please unzip the whole folder first: right-click the ZIP file and choose Extract All.
  pause
  exit /b
)
py -3 --version >nul 2>nul
if not errorlevel 1 (
  py -3 app.py
  pause
  exit /b
)
python --version >nul 2>nul
if not errorlevel 1 (
  python app.py
  pause
  exit /b
)
echo Python is not on this computer yet.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo Then open this file again.
start https://www.python.org/downloads/
pause
