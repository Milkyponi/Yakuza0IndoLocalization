#!/usr/bin/env bash
set -euo pipefail

echo "============================================================================"
echo "  YAKUZA 0 - UNINSTALL LOKALISASI BAHASA INDONESIA (Restore 100% Vanilla)"
echo "============================================================================"
echo ""

if pgrep -f "Yakuza0.exe" >/dev/null 2>&1; then
  echo "[ERROR] Yakuza 0 sedang berjalan! Tutup game terlebih dahulu."
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GAME_DATA=""

if [[ "${1:-}" != "" ]]; then
  if [[ -f "$1/media/data/bootpar/boot.par" ]]; then
    GAME_DATA="$1/media/data"
  elif [[ -f "$1/bootpar/boot.par" ]]; then
    GAME_DATA="$1"
  fi
fi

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
  echo "[ERROR] Folder Yakuza 0 tidak ditemukan!"
  exit 1
fi

python3 "$SCRIPT_DIR/y0_loc_tool.py" uninstall --game-data "$GAME_DATA" --progress
echo ""
echo "[SELESAI] Yakuza 0 berhasil dikembalikan ke 100% Bahasa Inggris original!"
