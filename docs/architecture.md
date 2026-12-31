# Arsitektur NEX OS

NEX OS adalah turunan Debian 13 "trixie" (stable, 13.8 saat dibangun). Kernel, driver, dan hampir semua paket diambil langsung dari Debian. NEX OS menambahkan identitas, konfigurasi, dan utilitas sendiri sebagai paket `.deb` biasa.

```
Kernel Debian + systemd + APT            <- pembaruan langsung dari Debian
  nex-base        identitas, firewall, zram, kebijakan update
  nex-branding    wallpaper, ikon, tema GTK/Qt/xfwm4, Plymouth, GRUB
  nex-tools       nex, nex-fetch, nex-doctor, nex-update, nex-settings, nex-backup, nex-agent (Rust)
  nex-hwinfo      laporan hardware (C)
  nex-welcome     panduan saat login pertama (Python/GTK 3)
  nex-assistant   jendela NEX Assistant (Python/GTK 3)
  nex-desktop-*   desktop: xfce (default), mate, cinnamon, kde, gnome
  nex-calamares-settings   hanya ada di sesi live, dihapus setelah instalasi
```

## Keputusan desain

| Keputusan | Alasan |
| --- | --- |
| Kernel Debian, bukan kernel sendiri | Mendapat pembaruan keamanan dan kernel bertanda tangan untuk Secure Boot. |
| Semua kustomisasi berupa `.deb` | Bisa ditingkatkan dan dihapus dengan bersih. Tidak ada file Debian yang ditimpa diam-diam. |
| Default XFCE di `/etc/xdg/nex-xfce` | Tidak bentrok dengan conffile milik paket XFCE. Pengaturan pengguna tetap menang. |
| `os-release` memakai `dpkg-divert` | Pembaruan `base-files` tidak menghapus identitas NEX OS. |
| `nex-service` tidak dibuat | Belum ada fungsi yang butuh daemon permanen. Firewall cukup unit systemd *oneshot*. |
| C hanya untuk `nex-hwinfo` | Hanya program ini yang memakai CPUID dan ioctl driver secara langsung. |
| Paket GRUB ada di ISO | Instalasi berjalan offline, dan BIOS atau UEFI dipilih otomatis. |
| Titik pulih memakai Timeshift | Sudah matang, ada di Debian, dan bisa memulihkan dari USB live. `nex-backup` hanya memilih opsi aman, memeriksa ruang disk, dan meminta konfirmasi. |
| Toko aplikasi adalah GNOME Software | Mendukung paket Debian dan Flatpak sekaligus. Fungsi update-nya dimatikan supaya semua update lewat NEX Update dan titik pulih. |
| Flathub harus dinyalakan pengguna | Dikelola pihak ketiga dan sebagian aplikasinya tidak open source. |
| Satu pustaka Calamares dibuat ulang dari sumber Debian dengan perbaikan satu baris | Calamares 3.3.14 membaca teks kemajuan dari thread yang salah, sehingga pemasang kadang berhenti saat menyalin file. Lihat `packages/patches`. |
| Pilihan desktop di Calamares ditunda | Butuh repository APT NEX OS yang online. Lihat roadmap. |

## Utilitas Rust

Workspace ada di `packages/rust`. `nex-common` berisi konfigurasi, log, validasi, dan eksekusi program. Tidak ada bagian yang meneruskan teks ke shell, kecuali perintah yang Anda setujui di `nex-agent`.

- `nex-update` menampilkan rencana APT, meminta konfirmasi, lalu menjalankan `apt-get`. `--yes` ditolak bila ada paket yang akan dihapus.
- `nex-backup` membuat, menampilkan, dan memulihkan titik pulih sistem lewat Timeshift.
- `nex-doctor` hanya membaca. Kode keluar: 0 sehat, 1 peringatan, 2 gagal.
- `nex-settings` menyimpan `~/.config/nex/settings.toml` dan menerapkannya ke desktop aktif.

## Terjemahan

Teks jendela ada di `apps/po/id.po`; `tests/check-translations.py` gagal kalau ada yang belum diterjemahkan. Alat Rust memakai `nex_common::i18n::tr(inggris, indonesia)`. Pilihan bahasa di NEX Welcome disimpan di `settings.toml` dan dibaca saat login oleh `/etc/X11/Xsession.d/56nex-language`.

## Keamanan bawaan

- Akun root terkunci; administrasi lewat `sudo`.
- `nex-firewall` menolak semua koneksi masuk, kecuali balasan, ICMP, serta DHCP/DNS untuk hotspot.
- Tidak ada server SSH dan tidak ada telemetry.
- Pembaruan keamanan Debian terpasang otomatis lewat `unattended-upgrades`.
- Alamat MAC Wi-Fi diacak saat memindai dan berbeda untuk tiap jaringan.
- Enkripsi disk (LUKS1) tersedia di installer. LUKS1 dipilih karena GRUB Debian belum bisa membuka LUKS2 dengan Argon2.
