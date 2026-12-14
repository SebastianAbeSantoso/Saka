@echo off
setlocal
cd /d "%~dp0"
title ULM Checker
set "PYTHON=py -3"
%PYTHON% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 set "PYTHON=python"
%PYTHON% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 (
  echo Install Python 3.10 or newer from https://www.python.org/downloads/windows/
  echo Then double-click Start-Checker.bat again.
  pause
  exit /b 1
)
echo Starting ULM Checker. Keep this window open for scheduled checks.
%PYTHON% -c "import requests, playwright; from zoneinfo import ZoneInfo; ZoneInfo('Asia/Makassar'); from ulm_checker.courses import _parse_html; _parse_html('<p>OK</p>')" >nul 2>nul
if errorlevel 1 (
  echo Installing checker dependencies...
  %PYTHON% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Dependency installation failed. Trying the local dashboard with available features.
  )
)
%PYTHON% dashboard.py
if errorlevel 1 pause
