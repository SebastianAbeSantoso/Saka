@echo off
setlocal
cd /d "%~dp0"
title Saka
set "PYTHON=py -3"
%PYTHON% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 set "PYTHON=python"
%PYTHON% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 (
  echo Pasang Python 3.10 atau versi yang lebih baru dari https://www.python.org/downloads/windows/
  echo Lalu klik dua kali Saka.bat lagi.
  pause
  exit /b 1
)
echo Memulai Saka. Biarkan jendela ini terbuka agar pemeriksaan terjadwal tetap berjalan.
%PYTHON% -c "import requests, playwright; from zoneinfo import ZoneInfo; ZoneInfo('Asia/Makassar'); from saka.courses import _parse_html; _parse_html('<p>OK</p>')" >nul 2>nul
if errorlevel 1 (
  echo Memasang paket yang diperlukan Saka...
  %PYTHON% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Pemasangan paket gagal. Saka akan mencoba membuka dasbor dengan fitur yang tersedia.
  )
)
%PYTHON% dashboard.py
if errorlevel 1 pause
