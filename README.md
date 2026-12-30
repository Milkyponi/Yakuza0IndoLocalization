<p align="center">
  <img src="banner.jpg" alt="Yakuza 0 — Lokalisasi Bahasa Indonesia v1.0.0" width="100%">
</p>

<h1 align="center">Yakuza 0 — Lokalisasi Bahasa Indonesia (v1.0.0)</h1>

<p align="center">
  <a href="https://github.com/Milkyponi/Yakuza0IndoLocalization/releases/latest">
    <img src="https://img.shields.io/badge/Release-v1.0.0%20(100%25%20Complete)-b91c1c?style=for-the-badge" alt="Release v1.0.0">
  </a>
  <img src="https://img.shields.io/badge/Strings-56.474%20Terpasang-d97706?style=for-the-badge" alt="56.474 Strings">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20Steam%20Deck-1f2937?style=for-the-badge" alt="Platform">
  <img src="https://img.shields.io/badge/Mode-Zero--DLL%20Auto--Patcher-15803d?style=for-the-badge" alt="Zero-DLL">
  <a href="https://trakteer.id/milkyponi">
    <img src="https://img.shields.io/badge/Trakteer-Dukung%20Proyek%20Ini-be1e2d?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Dukung via Trakteer">
  </a>
</p>

Mod lokalisasi **Bahasa Indonesia 100%** untuk **Yakuza 0** (PC Steam / RGG Old Engine) oleh **Milky Poni / Milky Brain**. Dirancang dengan gaya bahasa alami latar Jepang era **1988**, penyesuaian persona tiap tokoh (*Voice Register Sheet*), dan arsitektur **Zero-DLL Direct Patcher** yang ringan (~2,87 MB unduhan, tanpa file hak cipta SEGA, tanpa `YakuzaParless` / `dinput8.dll`).

---

## 📦 Unduh Rilis Terbaru

👉 **[Download `Yakuza_0_Indonesian_Translation_v1.0.0_Patcher.zip` (~2,87 MB)](https://github.com/Milkyponi/Yakuza0IndoLocalization/releases/latest)**

---

## ✨ Cakupan Lokalisasi (100% — 56.474 String Lintas 147 Arsip/File)

| Kategori Konten | Arsip Target | String Berubah | Status |
|---|---|---:|---|
| **Cutscene Cerita Utama (Ch. 1–17, Flashback, Recap, Epilog)** | `auth_w64_e/*.par` (114 arsip) | 3.303 | ✅ 100% |
| **Heat Actions & QTE** | `hact.par` (64 aksi) | 172 | ✅ 100% |
| **Subtitle Suara, Pertarungan & Jalan Kaki** | `soundpar/sound.par` (`.mfp`) | 2.184 | ✅ 100% |
| **Dialog Cerita Utama, Substory, Bisnis, Hostess, Toko, Bar, Snitch & AI Popup** | `wdr_par_c/wdr.par` (1.370 file) + `common.par` (9 file) | 41.682 | ✅ 100% |
| **Deskripsi Item, Ability, Ringkasan Cerita, Tips/Tutorial, Mail, Encounter Popup & System Strings** | `bootpar/boot.par` (11 file) | 6.581 | ✅ 100% |
| **Profil Karakter, Completion List, Tutorial, Cabaret/Real Estate, Dragon & Tiger, Climax Battles, CP Shrine** | `staypar/stay.par` (14 tabel) | 1.520 | ✅ 100% |
| **Pause Menu Tables, Minigame Completion, Extra & Bed of Styx Colosseum** | `pausepar_e/pause.par` (5 tabel) | 282 | ✅ 100% |
| **Pocket Circuit & Minigame (Baccarat, Cabaret, Catfight, Cho-Han, Poker)** | `minigame/pokecir.par` + 25 `.bin_c` | 750 | ✅ 100% |
| **Total Terpasang di Disk (Terverifikasi Forensik)** | **147 arsip/file** | **56.474** | ✅ **100%** |

---

## 🎯 Kebijakan Bahasa & Gaya Terjemahan

- **English UI / Indonesian Dialogue**:
  - Menu utama, opsi pengaturan, HUD tempur, tombol aksi, judul chapter/substory, nama item/senjata/gear/skill/toko/faksi (`Tojo Clan`, `Dojima Family`, `Omi Alliance`, `Kamurocho`, `Sotenbori`), serta honorifik Jepang (`-san`, `-chan`, `-kun`, `-sama`, `-han`, `Aniki`, `Oyabun`, `Kyodai`, `Sensei`) **tetap original** agar tetap selaras dengan panduan build/wiki komunitas.
  - Seluruh dialog cerita, cutscene, substory, barks, surat, profil karakter, dan deskripsi item/skill/tutorial diterjemahkan secara kontekstual dan non-literal.
- **Glosarium Istilah Kunci Yakuza 0**:
  - `Empty Lot` → **Tanah Kosong**
  - `Lord of the Night` → **Penguasa Malam**
  - `Dragon of Dojima` → **Naga Dojima**
  - `Mad Dog of Shimano` → **Anjing Gila Shimano**
  - `Five Billionaires` → **Lima Miliarder** · `Five Stars` → **Lima Bintang**
  - `Kamurocho Revitalization Project` → **Proyek Revitalisasi Kamurocho**
- **Persona Latar 1988**:
  - Kiryu muda (20 tahun) lugas & berprinsip; Majima (24 tahun, manajer Cabaret Grand) sopan elegan di hadapan tamu namun sarkastik dan tertekan di bawah pengawasan Sagawa; tanpa slang internet/Jakarta modern (`gue/lo`).

---

## 🛠️ Cara Pemasangan (1-Klik, Zero-DLL)

**Prasyarat:**
- **Yakuza 0** versi PC Steam (original/vanilla), dalam kondisi **tertutup** (tidak sedang berjalan).
- **Python 3** (tanpa perlu install library/pip apa pun — 100% stdlib).
  - *Linux / Steam Deck*: sudah terpasang bawaan.
  - *Windows*: unduh gratis di [python.org/downloads](https://www.python.org/downloads/) dan centang **"Add Python to PATH"**.
- Ruang disk kosong ~2 GB untuk menyimpan backup otomatis (`.orig.bak`).

### Windows
1. Unduh dan ekstrak `Yakuza_0_Indonesian_Translation_v1.0.0_Patcher.zip` ke folder mana saja.
2. Klik ganda **`INSTALL.bat`**.
3. Skrip otomatis mendeteksi folder instalasi *Yakuza 0* (atau meminta Anda menempelkan path folder game jika di lokasi kustom).
4. Tunggu ±1–2 menit hingga muncul `INSTALASI BERHASIL!`, lalu jalankan game dari Steam seperti biasa.

### Linux / Steam Deck (Proton)
1. Unduh dan ekstrak `Yakuza_0_Indonesian_Translation_v1.0.0_Patcher.zip`.
2. Buka terminal di folder hasil ekstrak, lalu jalankan:
   ```bash
   chmod +x INSTALL.sh UNINSTALL.sh
   ./INSTALL.sh
   ```
   *(Opsional: sertakan path langsung `./INSTALL.sh "/path/ke/Yakuza 0"`)*
3. Tunggu ±1–2 menit hingga selesai, lalu mainkan lewat Steam/Proton (tidak butuh *Launch Options* tambahan!).

### Cara Uninstall (Kembali ke 100% Vanilla)
- **Windows**: Klik ganda **`UNINSTALL.bat`**
- **Linux / Steam Deck**: Jalankan **`./UNINSTALL.sh`**
- Setiap file asli otomatis dicadangkan sebagai `*.orig.bak` sebelum patching, sehingga uninstall mengembalikan instalasi Anda 100% bit-for-bit original.

---

## 🐞 Laporan Bug & Masukan

Menemukan typo, teks terpotong, atau kalimat yang kurang pas dengan adegan? Silakan laporkan melalui tab **[Issues](https://github.com/Milkyponi/Yakuza0IndoLocalization/issues)** dengan menyertakan tangkapan layar atau nama bab/substory.

---

## ☕ Dukung Proyek Ini (Donate)

Proyek lokalisasi ini dibuat dan dibagikan **100% gratis** untuk komunitas gamer Indonesia. Jika Anda menikmati terjemahan ini dan ingin mendukung pembuatan mod lokalisasi Bahasa Indonesia untuk judul game berikutnya:

<p align="center">
  <a href="https://trakteer.id/milkyponi">
    <img src="https://img.shields.io/badge/☕%20Traktir%20Milky%20Poni-trakteer.id%2Fmilkyponi-be1e2d?style=for-the-badge" alt="Trakteer Milky Poni">
  </a>
</p>

👉 **[https://trakteer.id/milkyponi](https://trakteer.id/milkyponi)**
