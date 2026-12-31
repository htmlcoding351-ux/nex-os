# Roadmap

| Tahap | Isi | Status |
| --- | --- | --- |
| Alpha 0.1 | ISO XFCE, branding, installer, utilitas, NEX Assistant | selesai, lihat hasil uji di README |
| Alpha 0.3 | Repository APT NEX OS bertanda tangan | terbit |
| Alpha 0.4 | NEX Welcome, toko aplikasi, bahasa Indonesia, titik pulih | terbit, terakhir 0.4.1 |
| Alpha 0.5 | Siap sekolah dan kantor, pusat keamanan, tiga layout taskbar, Quick Settings, menu boot dua pintu | terbit |
| Alpha 0.6 | Desktop tambahan, NEX Laptop Check, model AI sendiri, dual boot yang aman | terbit, terakhir 0.6.2 |
| Alpha 0.7 | Pusat Kontrol NEX, `nex boot fix` untuk dual boot, installer berbahasa Indonesia | terbit |
| Alpha 0.8 | `nex-move`: pindah dari Windows; backup file pribadi dengan Deja Dup | terbit |
| Alpha 0.9 | Audit keamanan ([security.md](security.md)), NEX OS Recovery di menu boot | terbit |
| Alpha 0.9.1 | Perbaikan backup file pribadi ke USB (di 0.8 dan 0.9 aplikasinya tertutup sendiri) dan penghapusan desktop tambahan. Tes otomatis baru: backup ke USB, titik pulih di disk terenkripsi dan dari menu Recovery, hapus desktop | terbit |
| Alpha 0.10 | NEX Assistant baru (jawaban langsung tampil, PDF dan dokumen office, riwayat, penjelasan error), salin teks dari layar, riwayat clipboard, cahaya malam, alat berkas di klik kanan | terbit |
<<<<<<< HEAD
| Alpha 0.11 | NEX Search (`Super+S`), timer fokus, perekam layar. Putaran fitur terakhir sebelum Beta | dibuat |
| 0.12 | NEX Studio tahap 1: susun beberapa sumber, pratinjau, rekam. Lihat [Rencana NEX Studio](#rencana-nex-studio) | dibuat |
=======
| Alpha 0.11 | NEX Search (`Super+S`), timer fokus, perekam layar. Putaran fitur terakhir sebelum Beta | terbit |
| NEX Studio | Aplikasi rekam layar dan live streaming, lihat [Rencana NEX Studio](#rencana-nex-studio) | rencana |
>>>>>>> next/beta
| 1.0 Beta | Hanya perbaikan bug, dan syarat Beta di bawah terpenuhi | belum |
| RC | Tanpa fitur baru | belum |
| Stable | Dukungan mengikuti Debian 13 | belum |
| 2.0 | Fitur besar berikutnya, lihat [Rencana 2.0](#rencana-20) | rencana |

## Prioritas berikutnya

1. **Laptop fisik.** Wi-Fi, Bluetooth, suspend, kecerahan, tombol Fn, webcam, dan monitor eksternal tidak bisa diuji di QEMU.
2. **Desktop tambahan.** Diuji di mesin virtual tanpa GPU: pasang, login, kunci layar. Belum diuji di laptop asli. Dengan AVX emulasi QEMU, Cinnamon crash di penggambar CPU Mesa (llvmpipe); tanpa AVX stabil. Di mesin virtual tanpa akselerasi 3D, XFCE paling aman.

## Rencana Beta

NEX OS baru disebut Beta kalau semua ini terpenuhi:

- [ ] Laporan NEX Laptop Check dari laptop asli: Wi-Fi, suara, kecerahan, touchpad, dan suspend berfungsi, atau masalahnya tercatat.
- [ ] Terpasang di satu laptop asli, lewat USB, sampai login dan update.
- [x] MATE, Cinnamon, KDE, dan GNOME dites di mesin virtual, dan bisa dipilih tanpa mengetik perintah. Desktop tambahan diunduh, karena ISO sudah dekat batas 2 GiB.
- [x] Dual boot di sebelah disk tiruan Windows (BIOS dan UEFI), listrik mati mendadak, memori penuh, dan update dari versi sebelumnya dites otomatis sebelum setiap rilis.
- [ ] Dual boot dengan Windows asli di komputer asli.
- [x] NEX Laptop Check (`nex check`): tes perangkat keras dengan laporan tanpa data pribadi.

## Rencana NEX Studio

Rekam layar dan live streaming dengan tampilan NEX OS sendiri. Tahap 1 dibuat untuk 0.12; tahap lainnya masih rencana. Webcam dan mikrofon asli belum diuji, karena mesin virtual tidak punya.

**Mesin:** `libobs` dari Debian (30.2.3, lisensi GPL-2+). Kodenya terbuka, jadi tidak perlu reverse engineering. NEX Studio hanya membuat tampilannya sendiri di atas mesin itu, kode sumbernya terbuka dengan lisensi yang cocok dengan GPL, dan OBS Project disebut di halaman Tentang. Nama dan logo OBS tidak dipakai untuk aplikasi ini. Unduhan `obs-studio` dan pustakanya sekitar 8,5 MB di atas sistem NEX OS.

| Tahap | Isi | Selesai kalau |
| --- | --- | --- |
| 1 | Pratinjau, sumber layar, jendela, webcam, gambar, dan teks; rekam ke MKV atau MP4 | Video hasil rekaman lolos `ffprobe` di mesin virtual, dan pratinjau jalan tanpa GPU |
| 2 | Adegan, pindah adegan, mixer suara, peredam bising mikrofon, tombol pintas | Pindah adegan saat merekam tidak memutus video |
| 3 | Live ke YouTube, Twitch, atau server RTMP sendiri; sambung ulang otomatis; rekam sambil live | Siaran diterima server RTMP tiruan, termasuk setelah koneksi diputus |
| 4 | Encoder GPU (NVENC, VA-API) dan tes kecepatan yang memilih resolusi | Diuji di GPU asli |

Aturan keamanan: stream key disimpan di gnome-keyring, tidak pernah tampil di layar atau log. Mikrofon dan webcam mati sampai dipilih. Tidak ada siaran tanpa menekan tombol Live dan konfirmasi.

## Rencana 2.0

Ini rencana, belum dikerjakan. Fitur yang tidak lolos tes tidak ikut rilis.

| Fitur | Isi | Yang harus dibuktikan dulu |
| --- | --- | --- |
| AI tanpa internet | Memasang model di komputer sendiri dengan beberapa klik, dipilih menurut memori komputer | Lisensi model, ukuran unduhan, dan kecepatan di laptop 8 GB |
| Mengetik dengan suara | Suara jadi teks di komputer sendiri, bahasa Indonesia dan Inggris | Ketepatan bahasa Indonesia |
| Sambungan ke HP | Kirim berkas dan clipboard lewat jaringan rumah | Butuh port terbuka, jadi mati secara bawaan dan firewall hanya dibuka selama dipakai |
| Mode keluarga | Batas waktu dan daftar aplikasi untuk akun anak | Tidak bisa dilewati tanpa kata sandi admin |
| Update yang bisa dibatalkan dari menu boot | Setiap update punya titik kembali di menu boot | Butuh Btrfs, jadi hanya untuk instalasi baru |
| Desktop Wayland | Skala layar per monitor dan blur bawaan | Dukungan Wayland di XFCE pada Debian stable |
| Komputer ARM64 | ISO kedua | Perangkat asli untuk menguji |

## Isi 0.5: sekolah, kantor, dan keamanan

- LibreOffice (Writer, Calc, Impress), kamus Indonesia bila ada di Debian, printer, dan scanner di dalam ISO. Ukuran ISO harus tetap di bawah 2 GiB, batas berkas GitHub Releases.
- NEX Welcome mengelompokkan aplikasi: sekolah dan kantor, sehari-hari, coding.
- Pusat keamanan: status firewall, update, enkripsi disk, Secure Boot, kunci layar, dan titik pulih, dengan tombol untuk memperbaikinya.
- Layanan printer hanya mendengar di komputer sendiri. Printer jaringan dinyalakan pengguna.

## Isi 0.5: taskbar

Pengguna memilih salah satu layout di NEX Welcome atau `nex settings`:

| Layout | Bentuk |
| --- | --- |
| Floating Pill (default) | Satu bar melayang di bawah, sudut membulat |
| Dual-Bar Split | Panel tipis di atas untuk status, dock di bawah untuk aplikasi (mirip 0.4) |
| Edge-to-Edge Minimal | Menempel penuh di bawah |

- Tombol menu memakai logo NEX dengan gradasi, di ujung kiri.
- Aplikasi aktif ditandai garis tipis berwarna aksen; aplikasi yang di-minimize ditandai titik.
- Latar transparan 70–80% dengan blur. xfwm4 tidak punya blur, jadi picom (XRender) menggantikannya selama blur menyala. Blur mati secara bawaan, dan mode performa mematikannya.
- Quick Settings: Wi-Fi, Bluetooth, suara, baterai, dan kecerahan dalam satu kapsul di kanan.
- GPU: `nex gpu` menampilkan GPU, menjalankan aplikasi di GPU yang lebih kencang, memasang driver NVIDIA dari Debian, dan mengizinkan eGPU Thunderbolt. Belum diuji di GPU fisik.
- Penunjuk workspace berupa titik atau angka di sebelah tombol menu.
