@echo off
title H85 Convert GUI
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 run_gui.py
) else (
  python run_gui.py
)

if errorlevel 1 (
  echo.
  echo Failed to start.
  echo Please install Python 3 from https://www.python.org/downloads/windows/
  echo Make sure run_gui.py and the h85convert folder are in this directory.
  echo You can also open CMD here and run: python run_gui.py
)
pause
