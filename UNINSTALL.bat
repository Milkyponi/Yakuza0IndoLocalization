@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ============================================================================
echo   YAKUZA 0 - UNINSTALL LOKALISASI BAHASA INDONESIA (Restore 100%% Vanilla)
echo ============================================================================
echo.

tasklist /FI "IMAGENAME eq Yakuza0.exe" 2>nul | find /I "Yakuza0.exe" >nul
if %errorlevel%==0 (
    echo [ERROR] Yakuza 0 sedang berjalan! Tutup game terlebih dahulu lalu jalankan ulang UNINSTALL.bat.
    pause
    exit /b 1
)

set "PY_CMD="
py -3 --version >nul 2>&1 && set "PY_CMD=py -3"
if not defined PY_CMD (
    python --version >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
    python3 --version >nul 2>&1 && set "PY_CMD=python3"
)
if not defined PY_CMD (
    echo [ERROR] Python 3 tidak ditemukan!
    pause
    exit /b 1
)

set "SCRIPT_DIR=%~dp0"
set "GAME_DATA="

if exist "%SCRIPT_DIR%media\data\bootpar\boot.par" set "GAME_DATA=%SCRIPT_DIR%media\data"
if not defined GAME_DATA if exist "C:\Program Files (x86)\Steam\steamapps\common\Yakuza 0\media\data\bootpar\boot.par" set "GAME_DATA=C:\Program Files (x86)\Steam\steamapps\common\Yakuza 0\media\data"
if not defined GAME_DATA if exist "D:\SteamLibrary\steamapps\common\Yakuza 0\media\data\bootpar\boot.par" set "GAME_DATA=D:\SteamLibrary\steamapps\common\Yakuza 0\media\data"
if not defined GAME_DATA if exist "E:\SteamLibrary\steamapps\common\Yakuza 0\media\data\bootpar\boot.par" set "GAME_DATA=E:\SteamLibrary\steamapps\common\Yakuza 0\media\data"

if not defined GAME_DATA (
    echo Masukkan path folder utama "Yakuza 0":
    set /p "GAME_ROOT=> "
    set "GAME_ROOT=!GAME_ROOT:"=!"
    if exist "!GAME_ROOT!\media\data\bootpar\boot.par" (
        set "GAME_DATA=!GAME_ROOT!\media\data"
    ) else if exist "!GAME_ROOT!\bootpar\boot.par" (
        set "GAME_DATA=!GAME_ROOT!"
    )
)

if not defined GAME_DATA (
    echo [ERROR] Folder Yakuza 0 tidak ditemukan!
    pause
    exit /b 1
)

echo Mengembalikan semua file asli (.orig.bak) di:
echo   %GAME_DATA%
echo.

%PY_CMD% "%SCRIPT_DIR%y0_loc_tool.py" uninstall --game-data "%GAME_DATA%" --progress
if errorlevel 1 (
    echo [ERROR] Gagal mengembalikan file vanilla!
    pause
    exit /b 1
)

echo.
echo [SELESAI] Yakuza 0 berhasil dikembalikan ke 100%% Bahasa Inggris original!
pause
