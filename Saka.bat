
@echo off
setlocal
cd /d "%~dp0"
title Saka

set "PYTHON=py -3"

%PYTHON% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 set "PYTHON=python"

%PYTHON% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 (
    echo Pasang Python 3.10 atau versi yang lebih baru dari:
    echo https://www.python.org/downloads/windows/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Membuat virtual environment Saka...
    %PYTHON% -m venv .venv
    if errorlevel 1 (
        echo Gagal membuat virtual environment.
        pause
        exit /b 1
    )
)

set "PYTHON=.venv\Scripts\python.exe"

echo Memeriksa dependensi Saka...

%PYTHON% -c "import requests, bs4, playwright, playwright_stealth; from zoneinfo import ZoneInfo; ZoneInfo('Asia/Makassar'); from saka.courses import _parse_html" >nul 2>nul

if errorlevel 1 (
    echo Memasang paket yang diperlukan Saka...

    %PYTHON% -m pip install --upgrade pip
    if errorlevel 1 goto :install_error

    %PYTHON% -m pip install -r requirements.txt
    if errorlevel 1 goto :install_error
)

echo Memeriksa Firefox untuk Playwright...
%PYTHON% -m playwright install firefox
if errorlevel 1 goto :browser_error

echo.
echo Memulai Saka.
echo Biarkan jendela ini terbuka agar pemeriksaan terjadwal tetap berjalan.
echo.

%PYTHON% dashboard.py
if errorlevel 1 (
    echo.
    echo Saka berhenti dengan kesalahan.
    pause
)

endlocal
exit /b 0

:install_error
echo.
echo Pemasangan paket gagal.
pause
exit /b 1

:browser_error
echo.
echo Instalasi Firefox untuk Playwright gagal.
pause
exit /b 1