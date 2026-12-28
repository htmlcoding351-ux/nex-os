# Roadmap

| Tahap | Isi | Status |
| --- | --- | --- |
| Alpha 0.1 | ISO XFCE, branding, installer, utilitas, NEX Assistant | selesai, lihat hasil uji di README |
| Alpha 0.3 | Repository APT NEX OS bertanda tangan | rilis pertama terbit; naik versi belum diuji |
| Berikutnya | Uji di laptop fisik | belum |
| Beta | Pilihan desktop di Calamares, uji penuh MATE, Cinnamon, KDE, GNOME | belum |
| RC | Audit keamanan, terjemahan, uji upgrade | belum |
| Stable | Dukungan mengikuti Debian 13 | belum |

## Prioritas berikutnya

1. **Repository APT NEX OS.** Tanpa ini, paket Debian tetap diperbarui, tetapi paket `nex-*` harus dipasang manual.
2. **Laptop fisik.** Wi-Fi, Bluetooth, suspend, kecerahan, tombol Fn, webcam, dan monitor eksternal tidak bisa diuji di QEMU.
3. **Desktop tambahan.** Dependensinya terverifikasi, tampilannya belum diuji.
4. **Toggle grafis untuk `nex-settings`.**
