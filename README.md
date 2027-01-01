<p align="center"><img src="branding/logo/nex-wordmark.png" alt="NEX OS" width="360"></p>

**OS untuk semua.** NEX OS adalah sistem operasi berbasis Debian stable (13 "trixie") untuk sehari-hari, sekolah, kantor, dan coding: ringan, aman secara default, dengan tampilan cyber gelap yang konsisten dari layar boot sampai desktop.

> **Status: 0.13 Alpha.** Untuk diuji di mesin virtual atau USB live. Belum untuk komputer utama.

![Desktop NEX OS dalam mode live](docs/images/desktop.png)

| NEX Welcome | Toko aplikasi |
| --- | --- |
| ![Jendela NEX Welcome](docs/images/welcome.png) | ![Toko aplikasi dalam bahasa Indonesia](docs/images/store.png) |

## Isi

- **Dasar:** Debian 13, kernel dan paket resmi Debian, UEFI dan Legacy BIOS, live USB, installer Calamares dengan opsi enkripsi disk.
- **Desktop:** XFCE dengan tema NEX-Cyber, bar tipis di atas, dan dock dengan ikon membesar di bawah. MATE, Cinnamon, KDE, dan GNOME tersedia sebagai paket terpisah.
- **Panduan awal:** NEX Welcome mengatur bahasa, tampilan, model AI, dan alat coding saat login pertama.
- **Toko aplikasi:** GNOME Software untuk paket Debian, dan Flathub kalau dinyalakan.
- **Titik pulih:** dibuat otomatis sebelum setiap update; sistem bisa dikembalikan tanpa menyentuh folder home.
- **Bahasa:** Indonesia dan Inggris.
- **Utilitas:** `nex fetch`, `nex doctor`, `nex update`, `nex backup`, `nex settings` (Rust) dan `nex-hwinfo` (C).
- **NEX Assistant:** antarmuka chat dan `nex agent` untuk [Hermes Agent](docs/hermes-agent.md). Hermes sudah ada di ISO; Anda tinggal memilih model AI. Bisa membaca PDF, Word, dan Excel yang Anda lampirkan.
- **Alat harian:** cari aplikasi, berkas, pengaturan, dan hitung dari satu kotak (`Super+S`), rekam layar (`Super+Shift+R`), timer fokus, salin teks dari layar (`Super+Shift+T`), riwayat clipboard (`Super+V`), cahaya malam, dan klik kanan untuk membuat, menggabung, atau mengecilkan berkas. Semuanya bekerja tanpa internet.
- **NEX Studio:** susun layar, jendela, webcam, gambar, dan teks jadi satu video, lalu rekam ke MP4 atau MKV atau siarkan langsung ke YouTube, Twitch, atau server sendiri. Mesinnya libobs dari [OBS Project](https://obsproject.com); NEX Studio bukan buatan OBS Project. Ada juga versi untuk [Windows dan Android](https://htmlcoding351-ux.github.io/nex-os/docs/#studio), dengan mesin sendiri (`apps/studio-windows`, `apps/studio-android`).
- **Coding:** Git, GCC, CMake, Python, OpenSSH client, rustup.
- **Keamanan:** firewall aktif, tanpa server SSH, tanpa telemetry, root terkunci, pembaruan keamanan otomatis.

## Membangun dan menguji

```bash
sudo scripts/setup-build-env.sh
scripts/build-packages.sh
sudo scripts/build-iso.sh
scripts/validate-iso.sh
scripts/test-qemu.sh run uefi      # coba sendiri di jendela QEMU
```

Butuh Debian 13 atau Ubuntu 24.04, 20 GB disk kosong, dan Rust. Rincian ada di [docs/development.md](docs/development.md); cara memasang di [docs/installation.md](docs/installation.md).

## Unduh

Halaman download ada di `docs/index.html` (untuk GitHub Pages). [ISO terbaru ada di Releases](https://github.com/htmlcoding351-ux/nex-os/releases/latest): pilih berkas `.iso`. Berkas lain di sana dipakai oleh NEX Update.

## Hasil uji

Diuji 28 dan 29 Desember 2026 di QEMU, dengan ISO dan paket yang dibangun lokal. ISO di Releases dibuat oleh GitHub dari kode yang sama, lalu divalidasi dan dicoba menyala dengan UEFI sebelum terbit.

| Uji | Versi | Hasil |
| --- | --- | --- |
| Live, instalasi BIOS dan UEFI, enkripsi, Secure Boot (di GitHub dengan KVM) | 0.6.2 | lulus |
| Dual boot di sebelah disk tiruan Windows, BIOS dan UEFI: file utuh, dua sistem bisa dinyalakan | 0.6.2 | lulus |
| Stabilitas: listrik mati mendadak, memori penuh, 80 jendela, beban penuh | 0.6.2 | lulus |
| Update dari versi terbit sebelumnya | 0.6.2 | lulus |
| MATE, Cinnamon, KDE, GNOME: pasang, login, kunci layar | 0.6.2 | lulus |
| Validasi isi ISO | 0.6.2 | lulus |
| Instalasi UEFI dan instalasi BIOS: boot dari disk, login, dock, Hermes, NEX Welcome | 0.4 | lulus |
| Update 0.3 ke 0.4 lewat NEX Update, dengan titik pulih otomatis, lalu restart (UEFI) | 0.4 | lulus |
| Memulihkan titik pulih setelah sistem dirusak (BIOS dan UEFI) | 0.4 | lulus |
| Menambahkan Flathub dan mencari aplikasi | 0.4 | lulus |
| Live BIOS, dan live UEFI dengan safe graphics: Welcome, toko aplikasi, bahasa Indonesia | 0.4 | lulus |
| Repository update: tanda tangan, dan penolakan daftar yang diubah | 0.3 | lulus |
| Instalasi BIOS dengan enkripsi disk | 0.2 | lulus |
| Live dengan RAM 2 GB, dan live dengan Secure Boot | 0.2 | lulus |
| Pengaman NEX Assistant dengan Hermes bawaan dan model palsu | 0.2 | lulus |

**Belum diuji:** laptop fisik (Wi-Fi, Bluetooth, suspend, kecerahan, tombol Fn, webcam, monitor eksternal), VirtualBox, boot dari USB fisik, dual boot dengan Windows asli, partisi manual, titik pulih di disk terenkripsi, memasang aplikasi Flatpak sampai selesai.

**Masalah yang diketahui**

- Desktop selain XFCE tidak bisa dipilih di installer; pasang setelahnya.
- Sistem terenkripsi memakai LUKS1 karena GRUB harus bisa membukanya.
- QEMU tanpa KVM kadang crash saat boot UEFI. `test-qemu.sh` mendeteksinya dan mengulang tes.

## Struktur

| Folder | Isi |
| --- | --- |
| `packages/rust`, `packages/c` | Kode utilitas |
| `packages/debian` | Metadata paket `.deb` |
| `agent` | Aplikasi desktop NEX Assistant |
| `branding` | Logo, wallpaper, tema, ikon, dan skrip pembuatnya |
| `configs` | live-build, Calamares, GRUB, Plymouth, sistem |
| `desktops` | Setelan tiap desktop |
| `scripts`, `tests` | Build dan pengujian |
| `docs` | [Arsitektur](docs/architecture.md), [roadmap](docs/roadmap.md), panduan |

## Lisensi

Kode dan aset NEX OS: GPL-3.0-or-later. Seluruh gambar dibuat oleh `branding/src`. Paket Debian mengikuti lisensinya masing-masing; firmware non-free disertakan dari `non-free-firmware` Debian agar Wi-Fi dan grafis berfungsi. NEX OS tidak berafiliasi dengan Debian atau Nous Research.
