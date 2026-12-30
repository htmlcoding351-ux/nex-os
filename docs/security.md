# Keamanan NEX OS

Audit internal untuk versi 0.9 (30 Desember 2026). Ini bukan audit oleh pihak luar.

## Yang diperiksa otomatis

`tests/security/audit.sh` berjalan di setiap build, di sistem yang baru terpasang, dan menggagalkan build kalau ada masalah:

- program berhak root (setuid) yang tidak dikenal, file yang bisa diubah semua orang, dan file sistem yang bukan milik root;
- akun tanpa kata sandi, hash selain yescrypt, akun root kedua, `sudo` tanpa kata sandi, dan folder home yang bisa dibuka akun lain;
- port yang terbuka ke jaringan, firewall, AppArmor, dan server SSH;
- setelan kernel, sumber paket tanpa tanda tangan, dan update keamanan otomatis.

`.github/workflows/audit.yml` memeriksa pustaka Python dan Rust seminggu sekali terhadap daftar celah yang diketahui.

## Yang ditemukan dan diperbaiki di 0.9

| Temuan | Perbaikan |
|---|---|
| Hermes Agent 0.19.0 mengunci certifi, cryptography, Pillow, dan PyJWT di versi yang punya celah | Diganti versi baru, lihat `agent/hermes-security.txt` |
| Hermes mengunduh program pemindai (*tirith*) sendiri saat pertama dipakai | Dimatikan. Untuk menyalakan: `TIRITH_ENABLED=true` |
| *Recovery mode* tidak bisa dimasuki karena akun root terkunci | Menu pemulihan sendiri, dengan kata sandi akun administrator lewat PAM |
| Program bisa membaca memori program lain milik pengguna yang sama | `kernel.yama.ptrace_scope = 1` |
| `ntfs-3g` berjalan dengan hak root untuk semua orang | Hak itu dicabut; disk dibuka lewat udisks |

## Yang masih terbuka

- **CVE-2026-137940** (Pillow): belum ada versi yang memperbaiki. Hanya kena program yang membagi gambar dengan -1 lewat ImageMath.
- **CVE-2026-10221, CVE-2026-10224, CVE-2026-14625** (Hermes): menurut laporannya hanya kena versi sampai 0.12, April 2026, dan 0.15.2. NEX OS memakai 0.19.0. Daftar celah tidak mencatat versi yang memperbaiki, jadi kami tidak bisa memastikannya.
- Fitur Hermes yang kamu nyalakan sendiri bisa mengunduh pustaka tambahan dari pypi.org. Untuk melarang: `security.allow_lazy_installs: false` di `~/.hermes/config.yaml`.
- Orang yang memegang laptopmu bisa membaca disk yang tidak dienkripsi. Pilih enkripsi saat instalasi.

Menemukan celah? Laporkan lewat [GitHub](https://github.com/htmlcoding351-ux/nex-os/issues).
