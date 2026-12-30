#!/usr/bin/env bash
set -euo pipefail

echo "============================================================================"
echo "  YAKUZA 0 - LOKALISASI BAHASA INDONESIA v1.0.0 (Zero-DLL Auto-Patcher)"
echo "  Oleh Milky Brain / Milky Poni (https://trakteer.id/milkyponi)"
echo "============================================================================"
echo ""

if pgrep -f "Yakuza0.exe" >/dev/null 2>&1; then
  echo "[ERROR] Yakuza 0 sedang berjalan! Tutup game terlebih dahulu lalu jalankan ulang ./INSTALL.sh."
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 tidak ditemukan! Silakan instal Python 3 terlebih dahulu."
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GAME_DATA=""

# Cek argumen CLI opsional
if [[ "${1:-}" != "" ]]; then
  if [[ -f "$1/media/data/bootpar/boot.par" ]]; then
    GAME_DATA="$1/media/data"
  elif [[ -f "$1/bootpar/boot.par" ]]; then
    GAME_DATA="$1"
  fi
fi

# Deteksi otomatis Steam / Flatpak / mount points
if [[ -z "$GAME_DATA" ]]; then
  CANDIDATES=(
    "$SCRIPT_DIR/media/data"
    "$HOME/.local/share/Steam/steamapps/common/Yakuza 0/media/data"
    "$HOME/.steam/steam/steamapps/common/Yakuza 0/media/data"
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Yakuza 0/media/data"
    /mnt/*/SteamLibrary/steamapps/common/"Yakuza 0"/media/data
    /run/media/*/*/SteamLibrary/steamapps/common/"Yakuza 0"/media/data
  )
  for c in "${CANDIDATES[@]}"; do
    if [[ -f "$c/bootpar/boot.par" ]]; then
      GAME_DATA="$c"
      break
    fi
  done
fi

if [[ -z "$GAME_DATA" ]]; then
  echo "Folder instalasi 'Yakuza 0' tidak terdeteksi otomatis."
  read -r -p "Masukkan path folder utama 'Yakuza 0': " GAME_ROOT
  GAME_ROOT="${GAME_ROOT%\"}"
  GAME_ROOT="${GAME_ROOT#\"}"
  if [[ -f "$GAME_ROOT/media/data/bootpar/boot.par" ]]; then
    GAME_DATA="$GAME_ROOT/media/data"
  elif [[ -f "$GAME_ROOT/bootpar/boot.par" ]]; then
    GAME_DATA="$GAME_ROOT"
  fi
fi

if [[ -z "$GAME_DATA" || ! -f "$GAME_DATA/bootpar/boot.par" ]]; then
  echo "[ERROR] File 'media/data/bootpar/boot.par' tidak ditemukan!"
  exit 1
fi

echo "Folder data game ditemukan:"
echo "  $GAME_DATA"
echo ""
echo "Backup file asli (.orig.bak) akan dibuat otomatis sebelum memodifikasi arsip."
echo "Proses pemasangan memakan waktu ~1-2 menit (147 arsip/file). Mohon tunggu..."
echo ""

python3 "$SCRIPT_DIR/y0_loc_tool.py" deploy \
  --game-data "$GAME_DATA" \
  --cache-dir "$SCRIPT_DIR/y0_patch_data.json.gz" \
  --progress

echo ""
echo "============================================================================"
echo "  INSTALASI BERHASIL! Selamat bermain Yakuza 0 dalam Bahasa Indonesia!"
echo "  Ingin kembali ke Bahasa Inggris? Jalankan ./UNINSTALL.sh kapan saja."
echo "============================================================================"
