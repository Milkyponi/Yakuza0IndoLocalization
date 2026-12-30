@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ============================================================================
echo   YAKUZA 0 - LOKALISASI BAHASA INDONESIA v1.0.0 (Zero-DLL Auto-Patcher)
echo   Oleh Milky Brain / Milky Poni (https://trakteer.id/milkyponi)
echo ============================================================================
echo.

REM 1. Pastikan Yakuza0.exe tidak sedang berjalan
tasklist /FI "IMAGENAME eq Yakuza0.exe" 2>nul | find /I "Yakuza0.exe" >nul
if %errorlevel%==0 (
    echo [ERROR] Yakuza 0 sedang berjalan! Tutup game terlebih dahulu lalu jalankan ulang INSTALL.bat.
    echo.
    pause
    exit /b 1
)

REM 2. Deteksi Python 3
set "PY_CMD="
py -3 --version >nul 2>&1 && set "PY_CMD=py -3"
if not defined PY_CMD (
    python --version >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
    python3 --version >nul 2>&1 && set "PY_CMD=python3"
)
if not defined PY_CMD (
    echo [ERROR] Python 3 tidak ditemukan di sistem Anda!
    echo Silakan instal Python 3 gratis dari https://www.python.org/downloads/
    echo ^(Centang "Add Python to PATH" saat instalasi^), lalu jalankan ulang INSTALL.bat.
    echo.
    pause
    exit /b 1
)

REM 3. Deteksi otomatis folder instalasi Yakuza 0
set "SCRIPT_DIR=%~dp0"
set "GAME_DATA="

if exist "%SCRIPT_DIR%media\data\bootpar\boot.par" set "GAME_DATA=%SCRIPT_DIR%media\data"
if not defined GAME_DATA if exist "C:\Program Files (x86)\Steam\steamapps\common\Yakuza 0\media\data\bootpar\boot.par" set "GAME_DATA=C:\Program Files (x86)\Steam\steamapps\common\Yakuza 0\media\data"
if not defined GAME_DATA if exist "D:\SteamLibrary\steamapps\common\Yakuza 0\media\data\bootpar\boot.par" set "GAME_DATA=D:\SteamLibrary\steamapps\common\Yakuza 0\media\data"
if not defined GAME_DATA if exist "E:\SteamLibrary\steamapps\common\Yakuza 0\media\data\bootpar\boot.par" set "GAME_DATA=E:\SteamLibrary\steamapps\common\Yakuza 0\media\data"

if not defined GAME_DATA (
    echo Folder instalasi "Yakuza 0" tidak terdeteksi otomatis.
    echo Masukkan path folder utama "Yakuza 0" ^(contoh: D:\Games\SteamLibrary\steamapps\common\Yakuza 0^):
    set /p "GAME_ROOT=> "
    set "GAME_ROOT=!GAME_ROOT:"=!"
    if exist "!GAME_ROOT!\media\data\bootpar\boot.par" (
        set "GAME_DATA=!GAME_ROOT!\media\data"
    ) else if exist "!GAME_ROOT!\bootpar\boot.par" (
        set "GAME_DATA=!GAME_ROOT!"
    )
)

if not defined GAME_DATA (
    echo.
    echo [ERROR] File "media\data\bootpar\boot.par" tidak ditemukan di lokasi tersebut!
    echo Pastikan Anda memasukkan folder instalasi Yakuza 0 yang benar.
    echo.
    pause
    exit /b 1
)

echo Folder data game ditemukan:
echo   %GAME_DATA%
echo.
echo Backup file asli (.orig.bak) akan dibuat otomatis sebelum memodifikasi arsip.
echo Proses pemasangan memakan waktu sekitar 1-2 menit (147 arsip/file). Mohon tunggu...
echo.

%PY_CMD% "%SCRIPT_DIR%y0_loc_tool.py" deploy --game-data "%GAME_DATA%" --cache-dir "%SCRIPT_DIR%y0_patch_data.json.gz" --progress
if errorlevel 1 (
    echo.
    echo [ERROR] Terjadi kesalahan saat memasang mod!
    echo Pastikan game tidak sedang dibuka dan ruang disk mencukupi (~2 GB ruang sementara).
    echo.
    pause
    exit /b 1
)

echo.
echo ============================================================================
echo   INSTALASI BERHASIL! Selamat bermain Yakuza 0 dalam Bahasa Indonesia!
echo   Ingin kembali ke Bahasa Inggris? Jalankan UNINSTALL.bat kapan saja.
echo ============================================================================
echo.
pause
