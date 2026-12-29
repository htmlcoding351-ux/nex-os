# Membangun NEX OS

Butuh Debian 13 atau Ubuntu 24.04 (x86_64), 20 GB disk kosong, 4 GB RAM, dan Rust dari <https://rustup.rs>.

```bash
sudo scripts/setup-build-env.sh     # chroot Debian berisi live-build
scripts/build-packages.sh           # paket .deb ke output/packages
sudo scripts/build-iso.sh           # ISO ke output/
scripts/validate-iso.sh             # periksa isi ISO
scripts/test-qemu.sh live uefi      # uji sesi live
scripts/test-qemu.sh install bios   # uji instalasi ke disk virtual
scripts/test-qemu.sh install uefi --dualboot   # pasang di sebelah Windows tiruan
scripts/test-qemu.sh stability uefi  # setelah "install uefi": listrik mati, memori penuh, 80 jendela
scripts/test-qemu.sh run uefi       # pakai sendiri di jendela QEMU
```

Semua skrip hanya menulis di `build/` dan `output/`. Tidak ada yang menyentuh partisi host.

| Variabel | Fungsi |
| --- | --- |
| `NEX_MIRROR`, `NEX_SECURITY_MIRROR` | Mirror saat build. ISO tetap memakai mirror resmi Debian. |
| `NEX_COMPRESSION=xz` | ISO lebih kecil, build dan boot lebih lambat. |
| `SOURCE_DATE_EPOCH` | Waktu tetap untuk build yang dapat diulang. |

Di jaringan yang hanya mengizinkan HTTPS, jalankan `scripts/apt-cache-proxy.py` sebagai cache lokal.

## Tes

```bash
cd packages/rust && cargo test && cargo clippy --all-targets
make -C packages/c/nex-hwinfo check          # AddressSanitizer dan UBSan
tests/assistant/run.sh /usr/bin/nex-agent    # Hermes asli, model palsu
```

Tes QEMU memakai ISO tanpa modifikasi. Unit uji masuk lewat kredensial SMBIOS systemd, yang hanya ada di mesin virtual tersebut.

## Mengubah tampilan

Warna dan gambar dibuat oleh `branding/src/generate.py`, `xfwm4.py`, dan `icons.py`. Prompt untuk membuat versi alternatif dengan AI ada di `branding/prompts.md`.

## Reproducibility

Paket `.deb` identik byte demi byte untuk `SOURCE_DATE_EPOCH` dan compiler yang sama. ISO **belum** dibuktikan identik, karena isi mirror Debian berubah. `output/packages.manifest` mencatat versi setiap paket.

## Merilis versi baru

1. `scripts/set-version.sh 0.3.1`, lalu commit dan push.
2. Di GitHub: **Actions > Build NEX OS > Run workflow**.

Workflow membangun ISO, memvalidasi, menjalankan 13 kelompok tes di mesin virtual, lalu, hanya kalau semuanya lulus, menerbitkan ISO dan repository APT bertanda tangan di **Releases**. NEX OS yang sudah terpasang menerimanya lewat NEX Update.

Repository itu dibatasi untuk paket `nex-*` (`configs/system/60-nex.pref`) dan harus bertanda tangan kunci di `configs/system/nex-archive-keyring.asc`. Kunci privatnya hanya ada di secret GitHub `NEX_SIGNING_KEY`. Repository GitHub harus public supaya update bisa diunduh.
