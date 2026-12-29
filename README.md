<p align="center"><img src="branding/logo/nex-wordmark.png" alt="NEX OS" width="360"></p>

NEX OS adalah sistem operasi berbasis Debian stable (13 "trixie") untuk pemakaian harian dan coding: ringan, aman secara default, dengan tampilan cyber gelap yang konsisten dari layar boot sampai desktop.

> **Status: 0.4 Alpha.** Untuk diuji di mesin virtual atau USB live. Belum untuk komputer utama.

![Desktop NEX OS dalam mode live](docs/images/desktop.png)

## Isi

- **Dasar:** Debian 13, kernel dan paket resmi Debian, UEFI dan Legacy BIOS, live USB, installer Calamares dengan opsi enkripsi disk.
- **Desktop:** XFCE dengan tema NEX-Cyber, bar tipis di atas, dan dock dengan ikon membesar di bawah. MATE, Cinnamon, KDE, dan GNOME tersedia sebagai paket terpisah.
- **Utilitas:** `nex fetch`, `nex doctor`, `nex update`, `nex settings` (Rust) dan `nex-hwinfo` (C).
- **NEX Assistant:** antarmuka chat dan `nex agent` untuk [Hermes Agent](docs/hermes-agent.md). Hermes sudah ada di ISO; Anda tinggal memilih model AI.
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

Diuji 28 Desember 2026 di QEMU. ISO di Releases (0.3.0, SHA-256 `b829ecff…5c272`) dibuat oleh GitHub, divalidasi, dan dicoba menyala dengan UEFI. Tes lengkap di bawah memakai ISO yang dibangun lokal dari kode yang sama.

| Uji | Versi | Hasil |
| --- | --- | --- |
| Validasi isi ISO | 0.3 | lulus |
| Instalasi UEFI dan instalasi BIOS: boot dari disk, login, dock, Hermes | 0.3 | lulus |
| Repository update: tanda tangan, daftar paket, dan penolakan daftar yang diubah | 0.3 | lulus |
| Instalasi BIOS dengan enkripsi disk | 0.2 | lulus |
| Live BIOS, dan live UEFI dengan safe graphics | 0.3 | lulus |
| Live dengan RAM 2 GB, dan live dengan Secure Boot | 0.2 | lulus |
| Pengaman NEX Assistant dengan Hermes bawaan dan model palsu | 0.2 | lulus |

**Belum diuji:** laptop fisik (Wi-Fi, Bluetooth, suspend, kecerahan, tombol Fn, webcam, monitor eksternal), VirtualBox, boot dari USB fisik, dual boot, partisi manual, instalasi dengan Secure Boot, naik versi lewat NEX Update di dalam NEX OS, serta tampilan MATE, Cinnamon, KDE, dan GNOME.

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
